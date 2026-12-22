"""The shop's own writes to its orders collection.

This is the ONLY place that writes there. Dakiya reads orders through app/store.py and never writes.
"""
import secrets

from ..config import get_settings
from ..db import store_orders
from ..store import Order, _to_order
from ..utils import now

SOURCE = "dakiya-demo-store"  # marks our orders, so we never update one that the demo shop did not create


def new_order_number() -> str:
    return f"KI-{secrets.token_hex(4).upper()}"


def _set_path(doc: dict, path: str, value) -> None:
    """Write a nested value with dot notation. The opposite of utils.get_path."""
    *parents, last = path.split(".")
    for part in parents:
        doc = doc.setdefault(part, {})
    doc[last] = value


async def insert_pending(number: str, name: str, phone: str, amount_paise: int, rzp_order_id: str, item: str,
                         payment_status: str = "pending") -> None:
    s = get_settings()
    doc: dict = {"source": SOURCE, "item": item}
    for path, value in (
        (s.f_order_number, number),
        (s.f_customer_name, name),
        (s.f_customer_phone, phone),
        (s.f_payment_status, payment_status),
        (s.f_rzp_order_id, rzp_order_id),
        (s.f_amount, amount_paise / 100),  # the store keeps rupees, Razorpay uses paise
        (s.f_order_status, "placed"),
        (s.f_created_at, now()),
    ):
        _set_path(doc, path, value)
    await store_orders().insert_one(doc)


async def mark_paid(rzp_order_id: str) -> bool:
    """Returns False if the demo shop has no such order."""
    s = get_settings()
    res = await store_orders().update_one(
        {s.f_rzp_order_id: rzp_order_id, "source": SOURCE}, {"$set": {s.f_payment_status: "paid"}}
    )
    return res.matched_count == 1


async def list_recent(limit: int = 20) -> list[Order]:
    """The demo shop's own orders, newest first."""
    cursor = store_orders().find({"source": SOURCE}).sort(get_settings().f_created_at, -1).limit(limit)
    return [_to_order(d) async for d in cursor]


async def find(number: str) -> Order | None:
    doc = await store_orders().find_one({get_settings().f_order_number: number, "source": SOURCE})
    return _to_order(doc) if doc else None


async def set_shipping(number: str, status: str, awb: str | None = None) -> None:
    """The packing desk updates the order: its status, and the AWB once the courier has the parcel."""
    s = get_settings()
    changes = {s.f_order_status: status}
    if awb:
        changes[s.f_awb] = awb
    await store_orders().update_one({s.f_order_number: number, "source": SOURCE}, {"$set": changes})
