"""Read-only access to the shop's orders. Field names come from .env (F_* settings),
so the same code works whatever the Order model calls its fields."""

from dataclasses import dataclass
from typing import Any

from .config import get_settings
from .db import store_orders
from .utils import get_path, normalize_phone


@dataclass
class Order:
    id: str
    number: str
    customer_name: str
    phone: str | None
    payment_status: str | None
    rzp_order_id: str | None
    amount: Any
    awb: str | None
    status: str | None
    raw: dict


def _to_order(doc: dict) -> Order:
    s = get_settings()
    return Order(
        id=str(doc.get("_id")),
        number=str(get_path(doc, s.f_order_number, doc.get("_id"))),
        customer_name=get_path(doc, s.f_customer_name) or "Customer",
        phone=normalize_phone(get_path(doc, s.f_customer_phone)),
        payment_status=get_path(doc, s.f_payment_status),
        rzp_order_id=get_path(doc, s.f_rzp_order_id),
        amount=get_path(doc, s.f_amount),
        awb=get_path(doc, s.f_awb),
        status=get_path(doc, s.f_order_status),
        raw=doc,
    )


async def by_rzp_order_id(rzp_order_id: str) -> Order | None:
    doc = await store_orders().find_one({get_settings().f_rzp_order_id: rzp_order_id})
    return _to_order(doc) if doc else None


async def by_number(number: str) -> Order | None:
    doc = await store_orders().find_one({get_settings().f_order_number: number})
    return _to_order(doc) if doc else None


async def latest_by_phone(phone: str, limit: int = 3) -> list[Order]:
    """Match on the last 10 digits, since stores save numbers in many formats."""
    s = get_settings()
    last10 = (normalize_phone(phone) or "")[-10:]
    if len(last10) != 10:
        return []
    # allow spaces/dashes between digits: "+91 98765-43210" still matches
    pattern = r"\D*".join(last10) + r"\D*$"
    cursor = (
        store_orders()
        .find({s.f_customer_phone: {"$regex": pattern}})
        .sort(s.f_created_at, -1)
        .limit(limit)
    )
    return [_to_order(d) async for d in cursor]


async def by_awb(awb: str) -> Order | None:
    doc = await store_orders().find_one({get_settings().f_awb: awb})
    return _to_order(doc) if doc else None


async def shipped(limit: int = 200) -> list[Order]:
    """Newest orders that have an AWB: the ones worth asking the courier about."""
    s = get_settings()
    cursor = (
        store_orders()
        .find({s.f_awb: {"$exists": True, "$nin": [None, ""]}})
        .sort(s.f_created_at, -1)
        .limit(limit)
    )
    return [_to_order(d) async for d in cursor]
