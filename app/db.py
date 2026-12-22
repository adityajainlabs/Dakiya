"""Two Mongo connections:
- store_db  : the shop's database, READ-ONLY (we never write here)
- dakiya_db : Dakiya's own database for jobs and the event log
"""
from motor.motor_asyncio import AsyncIOMotorClient

from .config import get_settings
from .utils import now

# tz_aware=True below: dates come back with a timezone, so they can be compared with utils.now()
_store_client: AsyncIOMotorClient | None = None
_dakiya_client: AsyncIOMotorClient | None = None


DEMO_STORE_DB = "dakiya_demo_store"


def store_db():
    """The shop's database. If STORE_MONGO_URI / STORE_DB_NAME are empty we are in the demo: the sandbox
    shop then lives on Dakiya's own cluster, but in a separate database, so the two never mix."""
    global _store_client
    s = get_settings()
    if _store_client is None:
        _store_client = AsyncIOMotorClient(s.store_mongo_uri or s.dakiya_mongo_uri, tz_aware=True)
    return _store_client[s.store_db_name or DEMO_STORE_DB]


def store_orders():
    return store_db()[get_settings().store_orders_collection]


def dakiya_db():
    global _dakiya_client
    s = get_settings()
    if _dakiya_client is None:
        _dakiya_client = AsyncIOMotorClient(s.dakiya_mongo_uri, tz_aware=True)
    return _dakiya_client[s.dakiya_db_name]


async def init_indexes() -> None:
    db = dakiya_db()
    await db.jobs.create_index([("status", 1), ("due_at", 1)])
    await db.jobs.create_index("key")
    await db.events.create_index([("phone", 1), ("at", -1)])
    await db.events.create_index("type")
    await db.events.create_index([("order_no", 1), ("at", -1)])
    await db.shipments.create_index("awb", unique=True)
    await db.tickets.create_index([("kind", 1), ("order_no", 1), ("status", 1)])


async def log_event(type_: str, phone: str | None = None, **data) -> None:
    """Every step Dakiya takes is logged here. Used for demo metrics."""
    await dakiya_db().events.insert_one({"type": type_, "phone": phone, "at": now(), **data})
