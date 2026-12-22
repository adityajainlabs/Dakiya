import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import jobs
from .config import get_settings
from .db import dakiya_db, init_indexes
from .demo_store import panel as demo_panel
from .demo_store.routes import router as demo_store_router
from .flows import delivery, payment, returns  # noqa: F401  (registers job handlers)
from .routes import tools, webhooks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_indexes()
    stop = asyncio.Event()
    tasks = [asyncio.create_task(jobs.worker(stop)), asyncio.create_task(delivery.watcher(stop))]
    yield
    stop.set()
    await asyncio.gather(*tasks)


app = FastAPI(title="Dakiya", description="WhatsApp post-purchase support agent on Kipps.AI", lifespan=lifespan)
app.include_router(webhooks.router)
app.include_router(tools.router)
app.include_router(demo_store_router)
app.include_router(demo_panel.router)
app.include_router(demo_panel.mock_api)


@app.get("/health")
async def health():
    return {"ok": True, "dry_run": get_settings().dry_run}


@app.get("/stats")
async def stats():
    """Demo metrics from the event log."""
    rows = await dakiya_db().events.aggregate(
        [{"$group": {"_id": "$type", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}]
    ).to_list(None)
    return {r["_id"]: r["count"] for r in rows}
