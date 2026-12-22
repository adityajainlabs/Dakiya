"""Human handoff. Called by the agent (via /tools/escalate) or by Dakiya's own rules.

Reasons the AGENT escalates:
  damaged_item | angry_customer | payment_dispute | ai_failed_twice | customer_asked_human
Reasons DAKIYA escalates on its own:
  ndr_no_reply (customer silent after a failed delivery) | ndr_last_attempt (courier is about to give up)
  ndr_manual (courier must be updated by hand) | address_change | rto (parcel is coming back) | return_request
"""
from . import jobs, tickets
from .config import get_settings
from .db import log_event
from .kipps import kipps

REASONS = {
    "damaged_item", "angry_customer", "payment_dispute", "ai_failed_twice", "customer_asked_human",
    "ndr_no_reply", "ndr_last_attempt", "ndr_manual", "address_change", "rto", "return_request",
}


async def escalate(phone: str, reason: str, summary: str, order_no: str | None = None) -> dict:
    reason = reason if reason in REASONS else "other"
    fields = {"ticket_status": "escalated", "escalation_reason": reason}
    if order_no:
        fields["order_no"] = order_no
    # SAVE
    await kipps().upsert_contact(phone, fields=fields, tags=["escalated"])
    await tickets.open_ticket("escalation", phone, order_no, reason=reason, summary=summary)
    # ACTION: alert the store owner on WhatsApp with the AI-written summary
    owner = get_settings().owner_phone
    if owner:
        await kipps().send_template(owner, "dakiya_owner_alert", [reason, phone, order_no or "-", summary[:500]])
    await log_event("escalated", phone, reason=reason, order_no=order_no, summary=summary)
    return {"escalated": True, "reason": reason}


async def resolve(phone: str, order_no: str | None = None, outcome: str | None = None) -> dict:
    """The human is done. Close the customer's tickets, stop their follow-ups and tell Kipps.
    If a return was open, the customer also gets the outcome (e.g. "Return approve ho gaya...")."""
    closed = await tickets.close(phone, order_no)
    if not closed:
        return {"resolved": 0}
    for t in closed:  # a closed problem must not send reminders any more
        if t["order_no"]:
            await jobs.cancel(f"{t['kind']}:{t['order_no']}")
    # SAVE
    await kipps().upsert_contact(phone, fields={"ticket_status": "resolved"}, tags=["resolved"])
    # ACTION
    returned = next((t for t in closed if t["kind"] == "return"), None)
    if returned and outcome:
        await kipps().send_template(
            phone, "dakiya_return_update", [returned.get("name") or "Customer", returned["order_no"], outcome[:300]])
    await log_event("resolved", phone, order_no=order_no, kinds=sorted({t["kind"] for t in closed}), outcome=outcome)
    return {"resolved": len(closed)}
