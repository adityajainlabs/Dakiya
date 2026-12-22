"""Feature 5: returns.

  customer asks for a return (agent calls /tools/return-request)
      not delivered yet / outside RETURN_WINDOW_DAYS  -> not eligible, say why
      reason changed_mind                             -> exchange only (store policy)
      no photo yet                                    -> SAVE tag return-request, ask for an unboxing photo
      photo sent                                      -> SAVE ticket_status=return_requested
                                                         ACTION a human checks it (reason damaged_item / return_request)
      FOLLOW-UP after RETURN_FOLLOWUP_MIN, if still open:
          waiting for a photo -> remind the customer
          waiting for the team -> tell the customer it is being looked at, nudge the owner
  the team decides -> /tools/resolve sends `dakiya_return_update` with the outcome
"""
from datetime import timedelta

from .. import jobs, store, tickets
from ..config import get_settings
from ..db import log_event
from ..escalation import escalate
from ..kipps import kipps
from ..utils import now
from . import delivery

REASONS = {"damaged", "wrong_item", "defective", "changed_mind"}


def _key(order_no: str) -> str:
    return f"return:{order_no}"


async def request(order: store.Order, reason: str, has_photo: bool, note: str | None) -> dict:
    s = get_settings()
    phone, name, number = order.phone, order.customer_name, order.number

    parcel = await delivery.state_of(order)
    if not parcel or parcel["state"] != "delivered":
        return {"eligible": False, "why": "not_delivered",
                "reply": f"Order {number} abhi deliver nahi hua hai. Return delivery ke baad hi ho sakta hai."}
    if now() - parcel["updated_at"] > timedelta(days=s.return_window_days):
        await log_event("return_rejected", phone, order_no=number, why="window_over")
        return {"eligible": False, "why": "window_over",
                "reply": f"Order {number} ko deliver hue {s.return_window_days} din se zyada ho gaye hain, "
                         "isliye return nahi ho payega. Chahein to main team se baat karwa doon?"}
    if reason == "changed_mind":
        await log_event("return_rejected", phone, order_no=number, why="exchange_only")
        return {"eligible": False, "why": "exchange_only",
                "reply": "Pasand na aane par return nahi, sirf exchange hota hai. Exchange ke liye team se baat karwa doon?"}

    # SAVE
    await kipps().upsert_contact(
        phone, name=name, tags=["return-request"],
        fields={"order_no": number, "return_reason": reason,
                "ticket_status": "return_requested" if has_photo else "return_photo_pending"},
    )
    await tickets.open_ticket("return", phone, number, name=name, reason=reason,
                              stage="requested" if has_photo else "awaiting_photo")
    # FOLLOW-UP (one pending job per order, whichever stage it is in)
    await jobs.schedule("return_followup", s.return_followup_min * 60,
                        {"phone": phone, "name": name, "order_no": number}, key=_key(number))

    if not has_photo:
        await log_event("return_photo_asked", phone, order_no=number, reason=reason)
        return {"eligible": True, "need_photo": True,
                "reply": "Return ke liye item ki unboxing photo ya video yahin bhej dijiye 📷"}

    # ACTION: a person decides on a return, the AI only prepares the case
    await escalate(phone, "damaged_item" if reason == "damaged" else "return_request",
                   f"Return request for order {number}. Reason: {reason}. Photo received in chat. "
                   f"Customer wrote: {(note or '-')[:300]}", number)
    await log_event("return_requested", phone, order_no=number, reason=reason)
    return {"eligible": True, "need_photo": False,
            "reply": f"Order {number} ki return request team ko bhej di hai. 24 ghante mein yahin confirm karenge 🙏"}


@jobs.handler("return_followup")
async def return_followup(p: dict) -> None:
    ticket = await tickets.get("return", p["order_no"])
    if not ticket:  # already decided
        return
    if ticket.get("stage") == "awaiting_photo":
        status = "Photo ka intezaar hai. Photo bhejte hi request aage badhegi."
    else:
        status = "Team aapki request dekh rahi hai, jaldi confirm karenge."
        owner = get_settings().owner_phone
        if owner:  # the promise was 24 hours: remind the person who has to keep it
            await kipps().send_template(owner, "dakiya_owner_alert", [
                "return_pending", p["phone"], p["order_no"], "Return request is still waiting for a decision."])
    await kipps().send_template(p["phone"], "dakiya_return_update", [p["name"], p["order_no"], status])
    await kipps().upsert_contact(p["phone"], fields={"ticket_status": "followed_up"})
    await log_event("return_followup_sent", p["phone"], order_no=p["order_no"], stage=ticket.get("stage"))
