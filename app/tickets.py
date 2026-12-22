"""Open problems Dakiya is working on, kept in Dakiya's own DB (collection `tickets`).

A ticket answers one question for a follow-up job: "is this still open, and did the customer reply?"
kind: ndr | return | escalation.   One open ticket per (kind, order_no).
"""
from .db import dakiya_db
from .utils import now


async def get(kind: str, order_no: str | None) -> dict | None:
    return await dakiya_db().tickets.find_one({"kind": kind, "order_no": order_no, "status": "open"})


async def open_ticket(kind: str, phone: str, order_no: str | None, **data) -> dict:
    """Return the open ticket, creating it if needed. `data` is saved on it either way."""
    existing = await get(kind, order_no)
    if existing:
        if data:
            await update(kind, order_no, **data)
        return {**existing, **data}
    doc = {"kind": kind, "phone": phone, "order_no": order_no, "status": "open", "created_at": now(), **data}
    await dakiya_db().tickets.insert_one(doc)
    return doc


async def update(kind: str, order_no: str | None, **changes) -> None:
    await dakiya_db().tickets.update_one({"kind": kind, "order_no": order_no, "status": "open"}, {"$set": changes})


async def close(phone: str, order_no: str | None = None, kind: str | None = None) -> list[dict]:
    """Close this customer's open tickets (all of them, or one order / one kind). Returns what was closed."""
    query = {"phone": phone, "status": "open"}
    if order_no:
        query["order_no"] = order_no
    if kind:
        query["kind"] = kind
    closed = await dakiya_db().tickets.find(query).to_list(None)
    if closed:
        await dakiya_db().tickets.update_many(query, {"$set": {"status": "resolved", "resolved_at": now()}})
    return closed
