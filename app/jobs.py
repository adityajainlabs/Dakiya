"""Tiny persistent job queue in Mongo. Survives restarts, unlike asyncio.sleep.

schedule("payment_check", in_seconds=900, key="pay:order_x", payload={...})
A worker loop picks up due jobs every 20 s and runs the handler registered for the type.
"""
import asyncio
from datetime import timedelta
from typing import Awaitable, Callable

from pymongo import ReturnDocument

from .db import dakiya_db
from .utils import log, now

Handler = Callable[[dict], Awaitable[None]]
_handlers: dict[str, Handler] = {}


def handler(job_type: str):
    def deco(fn: Handler) -> Handler:
        _handlers[job_type] = fn
        return fn
    return deco


async def schedule(job_type: str, in_seconds: int, payload: dict, key: str | None = None) -> bool:
    """Returns False if a pending job with the same key already exists (dedupe)."""
    jobs = dakiya_db().jobs
    if key and await jobs.find_one({"key": key, "type": job_type, "status": "pending"}):
        return False
    await jobs.insert_one({
        "type": job_type, "key": key, "payload": payload, "status": "pending",
        "due_at": now() + timedelta(seconds=in_seconds), "created_at": now(), "attempts": 0,
    })
    return True


async def cancel(key: str) -> int:
    res = await dakiya_db().jobs.update_many(
        {"key": key, "status": "pending"}, {"$set": {"status": "cancelled", "done_at": now()}}
    )
    return res.modified_count


async def _run_once() -> None:
    jobs = dakiya_db().jobs
    while True:
        job = await jobs.find_one_and_update(
            {"status": "pending", "due_at": {"$lte": now()}},
            {"$set": {"status": "running", "started_at": now()}, "$inc": {"attempts": 1}},
            sort=[("due_at", 1)],
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            return
        fn = _handlers.get(job["type"])
        try:
            if not fn:
                raise RuntimeError(f"no handler for {job['type']}")
            await fn(job["payload"])
            await jobs.update_one({"_id": job["_id"]}, {"$set": {"status": "done", "done_at": now()}})
        except Exception as e:  # retry up to 3 times, 5 min apart
            log.exception("job %s failed", job["type"])
            retry = job["attempts"] < 3
            await jobs.update_one({"_id": job["_id"]}, {"$set": {
                "status": "pending" if retry else "failed", "error": str(e)[:500],
                "due_at": now() + timedelta(minutes=5),
            }})


async def worker(stop: asyncio.Event) -> None:
    log.info("job worker started")
    while not stop.is_set():
        try:
            await _run_once()
        except Exception:
            log.exception("worker loop error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=20)
        except asyncio.TimeoutError:
            pass
