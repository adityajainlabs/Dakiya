"""Features 2 and 3: order tracking updates, and failed delivery (NDR) rescue.

A watcher asks the courier about every shipped order (TRACKING_POLL_SECONDS). When the state changes:

  in_transit (first time) -> SAVE awb + delivery_status      ACTION `dakiya_order_shipped`
  out_for_delivery        -> SAVE                            ACTION `dakiya_out_for_delivery`
  delivered               -> SAVE, close the NDR ticket      FOLLOW-UP `dakiya_feedback` after FEEDBACK_DELAY_MIN
  returning               -> SAVE tag rto                    ACTION a human takes over (reason rto)
  delivery_failed         -> the NDR flow:
        SAVE tag ndr, count the attempt
        last attempt?  -> a human calls the customer (reason ndr_last_attempt)
        otherwise      -> ACTION `dakiya_delivery_failed` (asks for a new date or address)
                          FOLLOW-UP `dakiya_ndr_reminder` after NDR_REMINDER_MIN if the customer is silent
                          FOLLOW-UP a human takes over after NDR_ESCALATE_MIN more (reason ndr_no_reply)
  customer replies (agent calls /tools/reschedule-delivery):
        reattempt      -> courier is told, reminders stop
        change_address -> a human confirms it (an address change is how parcels get stolen)
"""
import asyncio

from .. import delhivery, jobs, store, tickets
from ..config import get_settings
from ..db import dakiya_db, log_event
from ..escalation import escalate
from ..kipps import kipps
from ..utils import log, now

FINAL = {"delivered", "returning"}


def _ndr_key(order_no: str) -> str:
    return f"ndr:{order_no}"


# ---------- watcher ----------
async def poll() -> int:
    """One pass over the shipped orders. Returns how many changed state."""
    shipments = dakiya_db().shipments
    changed = 0
    for order in await store.shipped():
        known = await shipments.find_one({"awb": order.awb})
        old = known["state"] if known else None
        if old in FINAL:
            continue
        try:
            tracking = await delhivery.track(order.awb)
        except Exception as e:  # courier is down: try again on the next pass
            log.warning("tracking failed for %s: %s", order.awb, e)
            continue
        new = (tracking or {}).get("state")
        if not new or new == old:
            continue
        # Save first: if a message fails below we must not send the earlier ones again on every pass
        await shipments.update_one(
            {"awb": order.awb},
            {"$set": {"state": new, "order_no": order.number, "phone": order.phone, "updated_at": now()},
             "$setOnInsert": {"first_seen": now()}},
            upsert=True,
        )
        changed += 1
        try:
            await on_change(order, old, new, tracking)
        except Exception as e:
            log.exception("delivery update failed for %s", order.number)
            await log_event("delivery_update_error", order.phone, order_no=order.number, state=new, error=str(e)[:300])
    return changed


async def watcher(stop: asyncio.Event) -> None:
    log.info("tracking watcher started")
    while not stop.is_set():
        try:
            await poll()
        except Exception:
            log.exception("tracking watcher error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=get_settings().tracking_poll_seconds)
        except asyncio.TimeoutError:
            pass


async def state_of(order: store.Order) -> dict | None:
    """What Dakiya last learned about this order's parcel: {"state", "updated_at", ...} or None."""
    return await dakiya_db().shipments.find_one({"awb": order.awb}) if order.awb else None


# ---------- state changes ----------
async def on_change(order: store.Order, old: str | None, new: str, tracking: dict) -> None:
    phone = order.phone
    if not phone:
        log.warning("order %s has no phone, cannot send delivery updates", order.number)
        return
    name, number = order.customer_name, order.number
    fields = {"order_no": number, "awb": order.awb, "delivery_status": new}
    await log_event("delivery_state", phone, order_no=number, old=old, new=new)

    if new == "delivery_failed":
        await _ndr_started(order, fields)
        return
    if new == "returning":
        await jobs.cancel(_ndr_key(number))
        await kipps().upsert_contact(phone, name=name, fields=fields, tags=["rto"])
        await escalate(phone, "rto", f"Order {number} is returning to the store (RTO). Call the customer: "
                                     "re-ship or refund as per policy.", number)
        return

    # SAVE
    await kipps().upsert_contact(phone, name=name, fields=fields)
    if new == "in_transit" and old is None:
        link = tracking.get("tracking_url") or f"Delhivery AWB {order.awb}"
        await kipps().send_template(phone, "dakiya_order_shipped", [name, number, link])
        await log_event("shipped_msg_sent", phone, order_no=number)
    elif new == "out_for_delivery":
        await kipps().send_template(phone, "dakiya_out_for_delivery", [name, number])
        await log_event("out_for_delivery_msg_sent", phone, order_no=number)
    elif new == "delivered":
        await jobs.cancel(_ndr_key(number))
        if await tickets.close(phone, number, "ndr"):
            await kipps().upsert_contact(phone, fields={"ticket_status": "resolved"}, tags=["resolved"])
            await log_event("ndr_recovered", phone, order_no=number)
        # FOLLOW-UP
        await jobs.schedule("delivery_feedback", get_settings().feedback_delay_min * 60,
                            {"phone": phone, "name": name, "order_no": number}, key=f"fb:{number}")


@jobs.handler("delivery_feedback")
async def delivery_feedback(p: dict) -> None:
    await kipps().send_template(p["phone"], "dakiya_feedback", [p["name"], p["order_no"]])
    await kipps().upsert_contact(p["phone"], fields={"feedback_status": "requested"})
    await log_event("feedback_msg_sent", p["phone"], order_no=p["order_no"])


# ---------- NDR ----------
async def _ndr_started(order: store.Order, fields: dict) -> None:
    s = get_settings()
    phone, name, number = order.phone, order.customer_name, order.number
    ticket = await tickets.open_ticket("ndr", phone, number, awb=order.awb, name=name, responded=False)
    attempts = ticket.get("attempts", 0) + 1
    await tickets.update("ndr", number, attempts=attempts)
    await jobs.cancel(_ndr_key(number))  # reminders from an earlier attempt are out of date now

    # SAVE
    await kipps().upsert_contact(
        phone, name=name, tags=["ndr"],
        fields={**fields, "ticket_status": "open", "ndr_attempts": str(attempts)},
    )
    if attempts >= s.ndr_max_attempts:
        # The courier will not try again by itself. A message is too slow now: a person must call.
        await escalate(phone, "ndr_last_attempt",
                       f"Delivery of order {number} failed {attempts} times. The parcel returns to the store "
                       "unless the customer is reached today.", number)
        return
    # ACTION
    await kipps().send_template(phone, "dakiya_delivery_failed", [name, number])
    await log_event("ndr_msg_sent", phone, order_no=number, attempt=attempts)
    # FOLLOW-UP
    await jobs.schedule("ndr_reminder", s.ndr_reminder_min * 60,
                        {"phone": phone, "name": name, "order_no": number}, key=_ndr_key(number))


async def _customer_is_silent(order_no: str) -> bool:
    ticket = await tickets.get("ndr", order_no)
    return bool(ticket) and not ticket.get("responded")


@jobs.handler("ndr_reminder")
async def ndr_reminder(p: dict) -> None:
    if not await _customer_is_silent(p["order_no"]):
        return
    await kipps().send_template(p["phone"], "dakiya_ndr_reminder", [p["name"], p["order_no"]])
    await kipps().upsert_contact(p["phone"], fields={"ticket_status": "followed_up"})
    await log_event("ndr_reminder_sent", p["phone"], order_no=p["order_no"])
    await jobs.schedule("ndr_escalate", get_settings().ndr_escalate_min * 60, p, key=_ndr_key(p["order_no"]))


@jobs.handler("ndr_escalate")
async def ndr_escalate(p: dict) -> None:
    if not await _customer_is_silent(p["order_no"]):
        return
    await escalate(p["phone"], "ndr_no_reply",
                   f"Delivery of order {p['order_no']} failed and the customer did not answer two WhatsApp "
                   "messages. Please call them before the parcel is returned.", p["order_no"])


async def customer_replied(order: store.Order, action: str, preferred_date: str | None, note: str | None) -> dict:
    """The agent passes on what the customer wants after a failed delivery."""
    phone, number = order.phone, order.number
    if not await tickets.get("ndr", number):
        return {"ok": False, "reply": f"Order {number} par abhi koi delivery issue pending nahi hai."}
    await jobs.cancel(_ndr_key(number))
    await tickets.update("ndr", number, responded=True, action=action, preferred_date=preferred_date)
    when = f" ({preferred_date})" if preferred_date else ""

    if action == "change_address":
        await kipps().upsert_contact(phone, fields={"ticket_status": "address_change_requested", "ndr_action": action})
        await escalate(phone, "address_change",
                       f"Order {number}: customer wants a different delivery address{when}. "
                       f"Customer wrote: {(note or '-')[:300]}. Policy: only the same pincode after dispatch.", number)
        await log_event("ndr_address_change", phone, order_no=number)
        return {"ok": True, "handoff": True,
                "reply": "Address badalne ki request maine store team ko de di hai, wo yahin confirm karenge 🙏"}

    took = await delhivery.request_reattempt(order.awb)
    await kipps().upsert_contact(phone, fields={"ticket_status": "reattempt_requested", "ndr_action": action})
    await log_event("ndr_reattempt_requested", phone, order_no=number, preferred_date=preferred_date, courier_ok=took)
    if not took:
        await escalate(phone, "ndr_manual",
                       f"Order {number}: customer wants delivery again{when}. Update the courier by hand.", number)
        return {"ok": True, "handoff": True,
                "reply": f"Theek hai, order {number} dobara deliver karwane ke liye team courier ko update kar rahi hai."}
    return {"ok": True, "handoff": False,
            "reply": f"Ho gaya ✅ Courier ko bol diya hai, order {number} dobara deliver hoga{when}. Phone on rakhiye."}
