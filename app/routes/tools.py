"""Endpoints the Kipps WhatsApp agent calls as functions during a chat.
Every call must carry the X-Tool-Key header (TOOLS_API_KEY), because these return customer data.
Responses are short and flat so the LLM can read them easily."""
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from .. import delhivery, store
from ..config import get_settings
from ..db import log_event
from ..escalation import escalate
from ..utils import normalize_phone


def require_key(x_tool_key: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_tool_key, get_settings().tools_api_key):
        raise HTTPException(401, "bad tool key")


router = APIRouter(prefix="/tools", tags=["agent-tools"], dependencies=[Depends(require_key)])


@router.get("/order-status")
async def order_status(phone: str, order_no: str | None = None):
    """'Mera order kahan hai?' Looks up the latest order(s) for this WhatsApp number."""
    p = normalize_phone(phone)
    orders = [await store.by_number(order_no)] if order_no else await store.latest_by_phone(p)
    orders = [o for o in orders if o and (not order_no or o.phone == p)]  # never leak another customer's order
    await log_event("tool_order_status", p, found=len(orders))
    if not orders:
        return {"found": False, "message": "No order found for this number. Ask for the order number."}
    out = []
    for o in orders:
        item = {"order_no": o.number, "payment_status": o.payment_status, "order_status": o.status}
        if o.awb:
            try:
                item["tracking"] = await delhivery.track(o.awb)
            except Exception:
                item["tracking"] = {"awb": o.awb, "status": "unavailable right now"}
        out.append(item)
    return {"found": True, "orders": out}


class EscalateIn(BaseModel):
    phone: str
    reason: str
    summary: str
    order_no: str | None = None


@router.post("/escalate")
async def escalate_tool(body: EscalateIn):
    return await escalate(normalize_phone(body.phone), body.reason, body.summary, body.order_no)
