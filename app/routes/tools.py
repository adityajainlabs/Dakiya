"""Endpoints the Kipps WhatsApp agent calls as functions during a chat.
Every call must carry the X-Tool-Key header (TOOLS_API_KEY), because these return customer data.
Responses are short and flat so the LLM can read them easily."""
import hmac
import re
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
                "message": "Could not verify who this is. Do not share any order details. "
                           "On WhatsApp: pass `phone` exactly as given in your instructions. "
                           "On a voice call: ask for the order number and the last 4 digits of the mobile "
                           "number used for the order, then call again with `order_no` and `last4`.",
                "reply": "Suraksha ke liye main sirf usi WhatsApp number ke order dikha sakta hoon jisse aap "
                         "abhi chat kar rahe hain. Kripya ek baar dobara message bhejiye."}


def _refusal(order_no: str | None = None, last4: str | None = None) -> dict:
    """Why we said no, as a next step the agent can act on. On a call the usual reasons are that it
    asked too early (no digits yet) or that speech-to-text misheard a digit."""
    if not (get_settings().voice_verify and order_no):
        return NOT_VERIFIED
    if len(re.sub(r"\D", "", last4 or "")) != 4:
        return {**NOT_VERIFIED, "need": "last4",
                "message": "Order number received. This is not a failure. Now ask ONLY for the last 4 digits of "
                           "the MOBILE number used for the order (not digits of the order number), then call "
                           "again with `order_no` and `last4`.",
                "reply": "Ab us mobile number ke aakhri chaar ank bataiye jisse order kiya tha."}
    return {**NOT_VERIFIED, "need": "confirm",
            "message": "The order number or the 4 digits did not match; a digit may have been misheard. Read both "
                       "back to the caller digit by digit, let them correct you, then call again. "
                       "Do not share any order details.",
            "reply": "Details match nahi hue. Main dobara bolti hoon, aap sahi kar dijiye."}


async def sender(raw: str | None, order_no: str | None = None,
                 last4: str | None = None) -> tuple[str | None, bool]:
    """(normalized phone, is it proven to be this customer?). See app/sender.py for why.
    WhatsApp proves it with the contact's token. A voice call has no token, so it may prove it with
    two things the caller knows: the order number and the last 4 digits of the mobile on that order."""
    phone, token = split_sender(raw)
    if is_sender(phone, token):
        return phone, True
    order = await _voice_order(order_no, last4)
    if order:
        await log_event("tool_voice_verified", order.phone, order_no=order.number)
        return order.phone, True
    await log_event("tool_sender_rejected", phone, voice_try=bool(order_no and last4))
    return phone, False


def _spoken_numbers(order_no: str) -> list[str]:
    """Speech-to-text writes 'KI-CAC26184' as 'ki cac 26184' or 'KICAC26184': try those spellings too."""
    compact = re.sub(r"[^A-Za-z0-9]", "", order_no).upper()
    return list(dict.fromkeys([order_no.strip(), compact, f"{compact[:2]}-{compact[2:]}"]))


async def _voice_order(order_no: str | None, last4: str | None) -> store.Order | None:
    """The order, only if `last4` matches the mobile number saved on it. Off unless VOICE_VERIFY=true."""
    digits = re.sub(r"\D", "", last4 or "")
    if not (get_settings().voice_verify and order_no and len(digits) == 4):
        return None
    for number in _spoken_numbers(order_no):
        order = await store.by_number(number)
        if order and order.phone:
            return order if hmac.compare_digest(order.phone[-4:], digits) else None
    return None


router = APIRouter(prefix="/tools", tags=["agent-tools"], dependencies=[Depends(require_key)])


@router.get("/order-status")
async def order_status(phone: str = "", order_no: str | None = None, last4: str | None = None):
    """'Mera order kahan hai?' Looks up the latest order(s) for this customer."""
    p, ok = await sender(phone, order_no, last4)
    if not ok:
        return _refusal(order_no, last4)
    orders = await _orders(p, order_no)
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


async def _orders(phone: str | None, order_no: str | None) -> list[store.Order | None]:
    if not order_no:
        return await store.latest_by_phone(phone)
    for number in _spoken_numbers(order_no):
        if order := await store.by_number(number):
            return [order]
    return []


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
    phone: str = ""
    last4: str | None = None  # voice calls only
    reason: str
    summary: str
    order_no: str | None = None


@router.post("/escalate")
async def escalate_tool(body: EscalateIn):
    p, ok = await sender(body.phone, body.order_no, body.last4)
    if not ok:
        return _refusal(body.order_no, body.last4)
    return await escalate(p, body.reason, body.summary, body.order_no)


# ---------- actions the agent can take for the customer ----------
NOT_FOUND = {"ok": False, "found": False,
             "reply": "Is WhatsApp number par ye order nahi mila. Order number check karke dobara bhejiye."}


async def _own_order(phone: str, order_no: str | None, ticket_kind: str | None = None) -> store.Order | None:
    """The customer's own order, or None. Same rule as order-status: the phone must match exactly.
    Without an order number we prefer the order that has an open ticket of `ticket_kind`."""
    p = normalize_phone(phone)
    found = await _orders(p, order_no)
    found = [o for o in found if p and o and o.phone == p]
    if ticket_kind:
        for o in found:
            if await tickets.get(ticket_kind, o.number):
                return o
    return found[0] if found else None


class RescheduleIn(BaseModel):
    phone: str = ""
    last4: str | None = None  # voice calls only
    # A voice agent sometimes leaves `action` out or sends a long sentence as the date. A 422 there
    # means dead air on the call, so we default to the plain re-attempt and trim instead of refusing.
    action: Literal["reattempt", "change_address"] = "reattempt"
    order_no: str | None = None
    preferred_date: str | None = None
    note: str | None = None


@router.post("/reschedule-delivery")
async def reschedule_delivery(body: RescheduleIn):
    """After a failed delivery: the customer wants it again (reattempt) or somewhere else (change_address)."""
    p, ok = await sender(body.phone, body.order_no, body.last4)
    if not ok:
        return _refusal(body.order_no, body.last4)
    order = await _own_order(p, body.order_no, "ndr")
    if not order:
        return NOT_FOUND
    return await delivery.customer_replied(
        order, body.action, (body.preferred_date or "")[:40] or None, (body.note or "")[:500] or None
    )


class ReturnIn(BaseModel):
    phone: str = ""
    last4: str | None = None  # voice calls only
    reason: Literal["damaged", "wrong_item", "defective", "changed_mind"]
    order_no: str | None = None
    has_photo: bool = False
    note: str | None = Field(default=None, max_length=500)


@router.post("/return-request")
async def return_request(body: ReturnIn):
    """Checks the return policy and opens the request. Call it again with has_photo=true once a photo arrives."""
    p, ok = await sender(body.phone, body.order_no, body.last4)
    if not ok:
        return _refusal(body.order_no, body.last4)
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
