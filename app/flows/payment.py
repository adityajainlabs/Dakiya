"""Feature 1: payment failed recovery.

  payment.failed webhook
      -> wait PAYMENT_CHECK_DELAY_MIN (customer often retries on their own)
      -> still unpaid?  SAVE contact (payment_status=failed, tag payment-issue)
                        ACTION send `dakiya_payment_issue` with a retry link
      -> wait PAYMENT_FOLLOWUP_DELAY_HOURS
      -> still unpaid?  FOLLOW-UP send `dakiya_payment_followup` (refund timeline)
  any payment captured -> cancel pending jobs, SAVE payment_status=paid, tag resolved
"""
from .. import jobs, razorpay, store
from ..config import get_settings
from ..db import log_event
from ..kipps import kipps
from ..utils import log, normalize_phone


def _key(rzp_order_id: str) -> str:
    return f"pay:{rzp_order_id}"


async def on_payment_failed(payment: dict) -> None:
    rzp_order_id = payment.get("order_id")
    phone = normalize_phone(payment.get("contact"))
    if not rzp_order_id:
        return
    s = get_settings()
    created = await jobs.schedule(
        "payment_check", s.payment_check_delay_min * 60,
        {"rzp_order_id": rzp_order_id, "phone": phone, "reason": payment.get("error_description")},
        key=_key(rzp_order_id),
    )
    await log_event("payment_failed", phone, rzp_order_id=rzp_order_id, scheduled=created,
                    reason=payment.get("error_description"))


async def on_payment_success(rzp_order_id: str | None, phone_raw: str | None) -> None:
    if not rzp_order_id:
        return
    cancelled = await jobs.cancel(_key(rzp_order_id))
    phone = normalize_phone(phone_raw)
    if phone and cancelled:
        # Only touch the contact if Dakiya had been tracking a problem for this order
        await kipps().upsert_contact(phone, fields={"payment_status": "paid"}, tags=["resolved"])
        await log_event("payment_recovered", phone, rzp_order_id=rzp_order_id)


async def _retry_link(order: store.Order) -> str:
    s = get_settings()
    if s.retry_mode == "payment_link" and order.amount:
        return await razorpay.create_payment_link(order.amount, order.number, order.customer_name, order.phone)
    return s.store_retry_url_template.format(order_number=order.number, order_id=order.id)


@jobs.handler("payment_check")
async def payment_check(p: dict) -> None:
    rzp_order_id = p["rzp_order_id"]
    if await razorpay.order_is_paid(rzp_order_id):
        await log_event("payment_self_recovered", p.get("phone"), rzp_order_id=rzp_order_id)
        return

    order = await store.by_rzp_order_id(rzp_order_id)
    phone = (order.phone if order else None) or p.get("phone")
    if not phone:
        log.warning("payment_check: no phone for %s", rzp_order_id)
        return
    name = order.customer_name if order else "Customer"
    number = order.number if order else rzp_order_id
    link = await _retry_link(order) if order else get_settings().store_retry_url_template

    # SAVE
    await kipps().upsert_contact(
        phone, name=name,
        fields={"order_no": number, "payment_status": "failed", "ticket_status": "open"},
        tags=["payment-issue"],
    )
    # ACTION
    await kipps().send_template(phone, "dakiya_payment_issue", [name, number, link])
    await log_event("payment_issue_msg_sent", phone, order_no=number, rzp_order_id=rzp_order_id)

    # FOLLOW-UP
    await jobs.schedule(
        "payment_followup", get_settings().payment_followup_delay_hours * 3600,
        {"rzp_order_id": rzp_order_id, "phone": phone, "name": name, "order_no": number},
        key=_key(rzp_order_id),
    )


@jobs.handler("payment_followup")
async def payment_followup(p: dict) -> None:
    if await razorpay.order_is_paid(p["rzp_order_id"]):
        await kipps().upsert_contact(p["phone"], fields={"payment_status": "paid"}, tags=["resolved"])
        await log_event("payment_recovered", p["phone"], rzp_order_id=p["rzp_order_id"])
        return
    await kipps().send_template(p["phone"], "dakiya_payment_followup", [p["name"], p["order_no"]])
    await kipps().upsert_contact(p["phone"], fields={"ticket_status": "followed_up"})
    await log_event("payment_followup_sent", p["phone"], order_no=p["order_no"])
