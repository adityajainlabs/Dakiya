"""Demo panel: plays the shop's packing desk and the courier, so every Dakiya flow can be shown on demand.

  Add paid order -> a paid order appears without going through Razorpay
  Ship           -> the shop saves an AWB on the order, the mock courier starts tracking it
  stage buttons  -> the mock courier moves the parcel (out for delivery, failed, delivered, returning)

Dakiya is not told about any of this. It finds out the same way it would with a real store and a real
courier: by reading the order and asking the courier for the AWB.
"""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .. import escalation, mock_delhivery
from ..config import get_settings
from ..db import dakiya_db
from ..flows import delivery
from ..routes.tools import _reply_text, _status_word, order_item
from . import orders
from .products import PRODUCTS
from .routes import indian_mobile

PAGE = Path(__file__).with_name("panel.html")
_FORWARD_HEADERS = ("x-forwarded-for", "x-forwarded-host", "forwarded", "x-real-ip", "cf-connecting-ip")


def require_local(request: Request) -> None:
    """The panel changes orders, so it only answers on the developer's own machine.
    A tunnel such as ngrok also connects from 127.0.0.1, but it always adds a forwarding header."""
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1") or any(h in request.headers for h in _FORWARD_HEADERS):
        raise HTTPException(403, "The demo panel only works on localhost")


router = APIRouter(prefix="/demo-panel", tags=["demo-panel"], dependencies=[Depends(require_local)])
mock_api = APIRouter(prefix="/mock-delhivery", tags=["mock-delhivery"])


@mock_api.get("/api/v1/packages/json/")
async def mock_tracking(waybill: str):
    """Same path and JSON shape as Delhivery's tracking API. It has no customer data in it."""
    return await mock_delhivery.raw(waybill)


@router.get("", response_class=HTMLResponse)
async def page() -> str:
    return PAGE.read_text(encoding="utf-8")


@router.get("/orders")
async def list_orders():
    out = []
    for o in await orders.list_recent():
        item = await order_item(o)
        out.append({
            "order_no": o.number, "name": o.customer_name, "phone_tail": (o.phone or "")[-4:],
            "item": o.raw.get("item"), "payment_status": o.payment_status, "order_status": o.status,
            "awb": o.awb, "state": _status_word(item),
            "agent_reply": _reply_text(item),  # exactly what /tools/order-status would tell the customer
            "dakiya_log": await _log_for(o.number),
        })
    return {"orders": out, "demo_phone": get_settings().demo_phone,
            "products": [{"id": p.id, "name": p.name} for p in PRODUCTS.values()]}


async def _log_for(number: str) -> list[dict]:
    """What Dakiya did for this order, oldest first: the SAVE -> ACTION -> FOLLOW-UP trail for the demo."""
    events = await dakiya_db().events.find({"order_no": number}).sort("at", -1).limit(12).to_list(None)
    return [{"type": e["type"], "at": e["at"].isoformat(),
             "detail": e.get("reason") or e.get("new") or e.get("why") or ""} for e in reversed(events)]


@router.post("/check-now")
async def check_now():
    """Do not wait for the next tracking pass: ask the courier now. Handy while recording the demo."""
    return {"changed": await delivery.poll()}


@router.post("/orders/{number}/resolve")
async def resolve_order(number: str):
    """The store team closes the case from the panel (in real life: from the Kipps inbox)."""
    order = await _demo_order(number)
    return await escalation.resolve(order.phone or "", number, "Team ne aapka case close kar diya hai.")


class SeedIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str
    product_id: str = "warli"


@router.post("/seed-order")
async def seed_order(body: SeedIn):
    """A paid order without Razorpay, for when the demo is about delivery and not about payment."""
    product = PRODUCTS.get(body.product_id)
    if not product:
        raise HTTPException(404, "Unknown product")
    phone = indian_mobile(body.phone)
    number = orders.new_order_number()
    await orders.insert_pending(number, body.name.strip() or "Demo Customer", phone, product.amount,
                                f"order_DEMO{number[3:]}", product.name, payment_status="paid")
    return {"order_no": number}


async def _demo_order(number: str):
    order = await orders.find(number)
    if not order:  # also true for a real store's order: the panel never touches those
        raise HTTPException(404, "No such demo order")
    return order


@router.post("/orders/{number}/ship")
async def ship(number: str):
    order = await _demo_order(number)
    if (order.payment_status or "").lower() != "paid":
        raise HTTPException(409, "This is a prepaid store: only a paid order can be shipped")
    if order.awb:
        raise HTTPException(409, "This order is already shipped")
    awb = mock_delhivery.new_awb()
    await mock_delhivery.set_stage(awb, "in_transit")
    await orders.set_shipping(number, "shipped", awb)
    return {"order_no": number, "awb": awb, "stage": "in_transit"}


class StageIn(BaseModel):
    stage: Literal["in_transit", "out_for_delivery", "delivery_failed", "delivered", "returning"]


@router.post("/orders/{number}/stage")
async def set_stage(number: str, body: StageIn):
    order = await _demo_order(number)
    if not order.awb:
        raise HTTPException(409, "Ship the order first")
    await mock_delhivery.set_stage(order.awb, body.stage)
    if body.stage == "delivered":  # a real shop marks the order done when the courier confirms
        await orders.set_shipping(number, "delivered")
    return {"order_no": number, "awb": order.awb, "stage": body.stage}
