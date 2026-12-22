"""Endpoints the Kipps WhatsApp agent calls as functions during a chat.
Every call must carry the X-Tool-Key header (TOOLS_API_KEY), because these return customer data.
Responses are short and flat so the LLM can read them easily."""
import hmac
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from .. import delhivery, store, tickets
from ..config import get_settings
from ..db import log_event
from ..escalation import escalate, resolve
from ..flows import delivery, returns
from ..sender import is_sender, split_sender
from ..utils import normalize_phone


def require_key(x_tool_key: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_tool_key, get_settings().tools_api_key):
        raise HTTPException(401, "bad tool key")


NOT_VERIFIED = {"ok": False, "found": False, "verified": False,
                "message": "Could not verify that this is the customer's own WhatsApp number. "
                           "Pass `phone` exactly as given in your instructions. Do not share any order details.",
                "reply": "Suraksha ke liye main sirf usi WhatsApp number ke order dikha sakta hoon jisse aap "
                         "abhi chat kar rahe hain. Kripya ek baar dobara message bhejiye."}


async def sender(raw: str | None) -> tuple[str | None, bool]:
    """(normalized phone, is it proven to be the customer who is chatting?). See app/sender.py for why."""
    phone, token = split_sender(raw)
    ok = is_sender(phone, token)
    if not ok:
        await log_event("tool_sender_rejected", phone)
    return phone, ok


router = APIRouter(prefix="/tools", tags=["agent-tools"], dependencies=[Depends(require_key)])


@router.get("/order-status")
async def order_status(phone: str, order_no: str | None = None):
    """'Mera order kahan hai?' Looks up the latest order(s) for this WhatsApp number."""
    p, ok = await sender(phone)
    if not ok:
        return NOT_VERIFIED
    orders = [await store.by_number(order_no)] if order_no else await store.latest_by_phone(p)
    # Never leak another customer's order. `p and` matters: an invalid phone gives None, and an order
    # without a phone is also None. The phone search matches only the last 10 digits, so check it too.
    orders = [o for o in orders if p and o and o.phone == p]
    await log_event("tool_order_status", p, found=len(orders))
    if not orders:
        return {"found": False, "message": "No order found for this number. Ask for the order number.",
                "reply": "Is WhatsApp number par koi order nahi mila. Apna order number bhejiye (jaise KI-1001)."}
    out = [await order_item(o) for o in orders]
    # Flat copies of the latest order: the Kipps Flow API node maps response fields by dot path,
    # so `reply` can be shown as-is and `latest_status` tested in a Condition node.
    latest = out[0]
    return {"found": True, "orders": out, "latest_order_no": latest["order_no"],
            "latest_status": _status_word(latest), "reply": _reply_text(latest)}


async def order_item(o: store.Order) -> dict:
    """What the agent may know about one order. No address, email or phone (Claude.md rule 6)."""
    item = {"order_no": o.number, "payment_status": o.payment_status, "order_status": o.status}
    if o.awb:
        try:
            item["tracking"] = await delhivery.track(o.awb)
        except Exception:  # the courier is down: still tell the customer that the parcel has left
            item["tracking"] = {"awb": o.awb, "state": "in_transit",
                                "status": "Shipped (live tracking is unavailable right now)"}
    return item


def _status_word(item: dict) -> str:
    """One simple word a Flow Condition node can branch on:
    payment_pending | processing | in_transit | out_for_delivery | delivery_failed | delivered | returning"""
    if (item.get("payment_status") or "").lower() in ("failed", "pending", "created"):
        return "payment_pending"
    t = item.get("tracking") or {}
    state = t.get("state") or delhivery.state_of(t.get("status"), t.get("status_type"), t.get("instructions"))
    return state or "processing"


def _reply_text(item: dict) -> str:
    """A ready-to-send Hinglish line, so the Flow agent needs no LLM for the common question."""
    no, t = item["order_no"], item.get("tracking") or {}
    word = _status_word(item)
    if word == "payment_pending":
        return f"Order {no} ki payment abhi complete nahi hui hai. Payment issue ke liye 'Payment' button dabaiye."
    if word == "delivered":
        return f"Order {no} deliver ho chuka hai ✅"
    if word == "processing":
        return f"Order {no} confirm hai aur pack ho raha hai. Ship hote hi tracking link bhej denge 📦"
    if word == "out_for_delivery":
        return f"Order {no} aaj delivery ke liye nikal chuka hai 🚚 Phone on rakhiye."
    if word == "delivery_failed":
        return f"Order {no} ki delivery ki koshish hui par parcel de nahi paye 😕 Hum dobara delivery karwa sakte hain."
    if word == "returning":
        return f"Order {no} wapas store ki taraf laut raha hai. Madad ke liye team se baat kijiye."
    line = f"Order {no}: {t.get('status') or 'in transit'}"
    if t.get("location"):
        line += f", abhi {t['location']} mein"
    if t.get("expected_delivery"):
        line += f". Expected delivery: {str(t['expected_delivery'])[:10]}"
    if t.get("tracking_url"):
        line += f". Track: {t['tracking_url']}"
    return line


class EscalateIn(BaseModel):
    phone: str
    reason: str
    summary: str
    order_no: str | None = None


@router.post("/escalate")
async def escalate_tool(body: EscalateIn):
    p, ok = await sender(body.phone)
    if not ok:
        return NOT_VERIFIED
    return await escalate(p, body.reason, body.summary, body.order_no)


# ---------- actions the agent can take for the customer ----------
NOT_FOUND = {"ok": False, "found": False,
             "reply": "Is WhatsApp number par ye order nahi mila. Order number check karke dobara bhejiye."}


async def _own_order(phone: str, order_no: str | None, ticket_kind: str | None = None) -> store.Order | None:
    """The customer's own order, or None. Same rule as order-status: the phone must match exactly.
    Without an order number we prefer the order that has an open ticket of `ticket_kind`."""
    p = normalize_phone(phone)
    found = [await store.by_number(order_no)] if order_no else await store.latest_by_phone(p)
    found = [o for o in found if p and o and o.phone == p]
    if ticket_kind:
        for o in found:
            if await tickets.get(ticket_kind, o.number):
                return o
    return found[0] if found else None


class RescheduleIn(BaseModel):
    phone: str
    action: Literal["reattempt", "change_address"]
    order_no: str | None = None
    preferred_date: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=500)


@router.post("/reschedule-delivery")
async def reschedule_delivery(body: RescheduleIn):
    """After a failed delivery: the customer wants it again (reattempt) or somewhere else (change_address)."""
    p, ok = await sender(body.phone)
    if not ok:
        return NOT_VERIFIED
    order = await _own_order(p, body.order_no, "ndr")
    if not order:
        return NOT_FOUND
    return await delivery.customer_replied(order, body.action, body.preferred_date, body.note)


class ReturnIn(BaseModel):
    phone: str
    reason: Literal["damaged", "wrong_item", "defective", "changed_mind"]
    order_no: str | None = None
    has_photo: bool = False
    note: str | None = Field(default=None, max_length=500)


@router.post("/return-request")
async def return_request(body: ReturnIn):
    """Checks the return policy and opens the request. Call it again with has_photo=true once a photo arrives."""
    p, ok = await sender(body.phone)
    if not ok:
        return NOT_VERIFIED
    order = await _own_order(p, body.order_no)
    if not order:
        return NOT_FOUND
    return await returns.request(order, body.reason, body.has_photo, body.note)


class ResolveIn(BaseModel):
    phone: str
    order_no: str | None = None
    outcome: str | None = Field(default=None, max_length=300)


@router.post("/resolve")
async def resolve_tool(body: ResolveIn):
    """The store team is done with this customer: close the tickets and stop the reminders."""
    return await resolve(normalize_phone(body.phone) or "", body.order_no, body.outcome)
