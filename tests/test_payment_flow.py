"""Feature 1: failed -> check after 15 min -> WhatsApp message -> follow-up after 6 h."""
from app import jobs

from .helpers import PHONE, make_order, send_webhook


async def job_states(mongo) -> list[tuple[str, str]]:
    return [(j["type"], j["status"]) async for j in mongo.dakiya.jobs.find().sort("created_at", 1)]


async def event_types(mongo) -> list[str]:
    return [e["type"] async for e in mongo.dakiya.events.find()]


async def test_failed_payment_full_flow(client, clock, mongo, sent):
    await mongo.orders.insert_one(make_order())
    await send_webhook(client, "payment.failed")

    # Before 15 minutes: the customer may still retry on their own, so stay quiet
    clock.advance(minutes=14)
    await jobs._run_once()
    assert sent.templates == [] and sent.contacts == []

    # After 15 minutes: SAVE + ACTION
    clock.advance(minutes=1)
    await jobs._run_once()
    assert sent.contacts == [{
        "phone": PHONE,
        "fields": {"order_no": "KI-1001", "payment_status": "failed", "ticket_status": "open"},
        "tags": ["payment-issue"],
    }]
    assert sent.templates == [
        (PHONE, "dakiya_payment_issue", ["Asha", "KI-1001", "https://shop.test/orders/KI-1001"]),
    ]
    assert await job_states(mongo) == [("payment_check", "done"), ("payment_followup", "pending")]

    # Just before 6 hours: no reminder yet
    clock.advance(hours=5, minutes=59)
    await jobs._run_once()
    assert len(sent.templates) == 1

    # After 6 hours: FOLLOW-UP
    clock.advance(minutes=1)
    await jobs._run_once()
    assert sent.templates[1:] == [(PHONE, "dakiya_payment_followup", ["Asha", "KI-1001"])]
    assert sent.contacts[-1]["fields"] == {"ticket_status": "followed_up"}
    assert await job_states(mongo) == [("payment_check", "done"), ("payment_followup", "done")]
    assert await event_types(mongo) == ["payment_failed", "payment_issue_msg_sent", "payment_followup_sent"]


async def test_repeated_failed_webhook_sends_only_one_message(client, clock, mongo, sent):
    await mongo.orders.insert_one(make_order())
    await send_webhook(client, "payment.failed")
    await send_webhook(client, "payment.failed")

    clock.advance(minutes=15)
    await jobs._run_once()
    assert len(sent.templates) == 1


async def test_success_before_check_cancels_job_and_sends_nothing(client, clock, mongo, sent):
    await mongo.orders.insert_one(make_order())
    await send_webhook(client, "payment.failed")
    await send_webhook(client, "payment.captured")
    assert await job_states(mongo) == [("payment_check", "cancelled")]
    assert sent.contacts == [{"phone": PHONE, "fields": {"payment_status": "paid"}, "tags": ["resolved"]}]

    clock.advance(days=1)
    await jobs._run_once()
    assert sent.templates == []


async def test_success_after_message_cancels_followup(client, clock, mongo, sent):
    await mongo.orders.insert_one(make_order())
    await send_webhook(client, "payment.failed")
    clock.advance(minutes=15)
    await jobs._run_once()

    await send_webhook(client, "payment.captured")
    assert await job_states(mongo) == [("payment_check", "done"), ("payment_followup", "cancelled")]

    clock.advance(days=1)
    await jobs._run_once()
    assert [t[1] for t in sent.templates] == ["dakiya_payment_issue"]
    assert "payment_recovered" in await event_types(mongo)


async def test_success_does_not_cancel_another_orders_job(client, mongo):
    await jobs.schedule("payment_check", 900, {"rzp_order_id": "order_OTHER"}, key="pay:order_OTHER")
    await send_webhook(client, "payment.captured")  # for order_TEST1
    assert await job_states(mongo) == [("payment_check", "pending")]


async def test_check_stays_quiet_if_razorpay_says_paid(client, clock, mongo, sent, razorpay_payments):
    """The success webhook can get lost, so the job also asks Razorpay before messaging."""
    await mongo.orders.insert_one(make_order())
    await send_webhook(client, "payment.failed")
    razorpay_payments.append({"status": "captured"})

    clock.advance(minutes=15)
    await jobs._run_once()
    assert sent.templates == []
    assert await job_states(mongo) == [("payment_check", "done")]
    assert "payment_self_recovered" in await event_types(mongo)
