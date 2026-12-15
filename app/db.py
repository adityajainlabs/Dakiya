"""Two Mongo connections:
- store_db  : the shop's database, READ-ONLY (we never write here)
- dakiya_db : Dakiya's own database for jobs and the event log
"""
from motor.motor_asyncio import AsyncIOMotorClient

from .config import get_settings
from .utils import now

_store_client: AsyncIOMotorClient | None = None
_dakiya_client: AsyncIOMotorClient | None = None


def store_orders():
    global _store_client
    s = get_settings()
    if _store_client is None:
        _store_client = AsyncIOMotorClient(s.store_mongo_uri)
    return _store_client[s.store_db_name][s.store_orders_collection]


def dakiya_db():
    global _dakiya_client
    s = get_settings()
    if _dakiya_client is None:
        _dakiya_client = AsyncIOMotorClient(s.dakiya_mongo_uri)
    return _dakiya_client[s.dakiya_db_name]


async def init_indexes() -> None:
    db = dakiya_db()
    await db.jobs.create_index([("status", 1), ("due_at", 1)])
    await db.jobs.create_index("key")
    await db.events.create_index([("phone", 1), ("at", -1)])
    await db.events.create_index("type")


async def log_event(type_: str, phone: str | None = None, **data) -> None:
    """Every step Dakiya takes is logged here. Used for demo metrics."""
    await dakiya_db().events.insert_one({"type": type_, "phone": phone, "at": now(), **data})
