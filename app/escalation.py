"""Human handoff. Called by the agent (via /tools/escalate) or by Dakiya's own rules.

Reasons Dakiya escalates:
  damaged_item | angry_customer | payment_dispute | ai_failed_twice | customer_asked_human
"""
from .config import get_settings
from .db import log_event
from .kipps import kipps

REASONS = {"damaged_item", "angry_customer", "payment_dispute", "ai_failed_twice", "customer_asked_human"}


async def escalate(phone: str, reason: str, summary: str, order_no: str | None = None) -> dict:
    reason = reason if reason in REASONS else "other"
    fields = {"ticket_status": "escalated", "escalation_reason": reason}
    if order_no:
        fields["order_no"] = order_no
    # SAVE
    await kipps().upsert_contact(phone, fields=fields, tags=["escalated"])
    # ACTION: alert the store owner on WhatsApp with the AI-written summary
    owner = get_settings().owner_phone
    if owner:
        await kipps().send_template(owner, "dakiya_owner_alert", [reason, phone, order_no or "-", summary[:500]])
    await log_event("escalated", phone, reason=reason, order_no=order_no, summary=summary)
    return {"escalated": True, "reason": reason}
