"""Tracking updates, failed delivery (NDR), returns and closing a case.
The demo panel plays the shop and the courier; Dakiya finds out through delivery.poll()."""
from datetime import timedelta

import pytest

from app import jobs
from app.flows import delivery
from app.utils import now

from .conftest import TOOL_KEY
from .helpers import OTHER_PHONE, PHONE

KEY = {"X-Tool-Key": TOOL_KEY}
OWNER = "919000000001"


@pytest.fixture
async def order(client) -> str:
    """A paid, shipped order of PHONE that Dakiya has already seen once."""
    r = await client.post("/demo-panel/seed-order", json={"name": "Asha", "phone": PHONE, "product_id": "warli"})
    number = r.json()["order_no"]
    await client.post(f"/demo-panel/orders/{number}/ship")
    await delivery.poll()
    return number


@pytest.fixture
def owner(settings, monkeypatch):
    monkeypatch.setattr(settings, "owner_phone", OWNER)


async def courier_says(client, number: str, stage: str) -> None:
    assert (await client.post(f"/demo-panel/orders/{number}/stage", json={"stage": stage})).status_code == 200
    await delivery.poll()


async def tool(client, path: str, **body) -> dict:
    r = await client.post(f"/tools/{path}", json={"phone": PHONE, **body}, headers=KEY)
    assert r.status_code == 200
    return r.json()


def names(sent) -> list[str]:
    return [t[1] for t in sent.templates]


async def events(mongo) -> list[str]:
    return [e["type"] async for e in mongo.dakiya.events.find()]


async def run_after(clock, **delta) -> None:
    clock.advance(**delta)
    await jobs._run_once()


# ---------- tracking updates ----------
async def test_shipped_message_and_contact_saved_once(order, sent):
    assert sent.templates[0][:2] == (PHONE, "dakiya_order_shipped")
    assert sent.templates[0][2][:2] == ["Asha", order]
    assert sent.contacts[0]["fields"]["delivery_status"] == "in_transit"
    assert sent.contacts[0]["fields"]["awb"].startswith("DKY")
    await delivery.poll()  # nothing changed at the courier: no second message
    assert names(sent) == ["dakiya_order_shipped"]


async def test_out_for_delivery_then_delivered_then_feedback(client, order, sent, clock, mongo):
    await courier_says(client, order, "out_for_delivery")
    await courier_says(client, order, "delivered")
    assert names(sent) == ["dakiya_order_shipped", "dakiya_out_for_delivery"]
    assert sent.contacts[-1]["fields"]["delivery_status"] == "delivered"

    await run_after(clock, minutes=119)
    assert "dakiya_feedback" not in names(sent)
    await run_after(clock, minutes=1)
    assert sent.templates[-1] == (PHONE, "dakiya_feedback", ["Asha", order])

    await courier_says(client, order, "delivery_failed")  # a delivered parcel is final: ignore later noise
    assert "dakiya_delivery_failed" not in names(sent)


async def test_courier_outage_is_retried_on_the_next_pass(client, order, sent, monkeypatch):
    await client.post(f"/demo-panel/orders/{order}/stage", json={"stage": "out_for_delivery"})
    real = delivery.delhivery.track

    async def down(awb):
        raise RuntimeError("courier is down")
    monkeypatch.setattr(delivery.delhivery, "track", down)
    assert await delivery.poll() == 0
    monkeypatch.setattr(delivery.delhivery, "track", real)
    assert await delivery.poll() == 1
    assert names(sent)[-1] == "dakiya_out_for_delivery"


# ---------- NDR ----------
async def test_ndr_silent_customer_gets_reminder_then_a_human(client, order, sent, clock, owner, mongo):
    await courier_says(client, order, "delivery_failed")
    assert sent.templates[-1] == (PHONE, "dakiya_delivery_failed", ["Asha", order])
    assert sent.contacts[-1]["tags"] == ["ndr"] and sent.contacts[-1]["fields"]["ndr_attempts"] == "1"

    await run_after(clock, minutes=240)
    assert sent.templates[-1] == (PHONE, "dakiya_ndr_reminder", ["Asha", order])

    await run_after(clock, minutes=1200)
    assert sent.templates[-1][:2] == (OWNER, "dakiya_owner_alert")
    assert sent.templates[-1][2][0] == "ndr_no_reply"
    assert sent.contacts[-1]["tags"] == ["escalated"]


async def test_ndr_reattempt_tells_the_courier_and_stops_reminders(client, order, sent, clock, owner):
    await courier_says(client, order, "delivery_failed")
    body = await tool(client, "reschedule-delivery", action="reattempt", preferred_date="kal shaam")
    assert body["ok"] and not body["handoff"] and "kal shaam" in body["reply"]
    assert sent.contacts[-1]["fields"]["ticket_status"] == "reattempt_requested"

    status = (await client.get("/tools/order-status", params={"phone": PHONE}, headers=KEY)).json()
    assert status["latest_status"] == "in_transit"  # the mock courier took the request

    await run_after(clock, hours=48)
    assert names(sent).count("dakiya_ndr_reminder") == 0 and OWNER not in [t[0] for t in sent.templates]

    await courier_says(client, order, "delivered")
    assert sent.contacts[-1] == {"phone": PHONE, "fields": {"ticket_status": "resolved"}, "tags": ["resolved"]}


async def test_ndr_address_change_goes_to_a_human(client, order, sent, owner):
    await courier_says(client, order, "delivery_failed")
    body = await tool(client, "reschedule-delivery", action="change_address", note="Flat 4, same building")
    assert body["ok"] and body["handoff"]
    assert sent.templates[-1][2][0] == "address_change" and "Flat 4" in sent.templates[-1][2][3]


async def test_third_failed_attempt_skips_the_message_and_calls_a_human(client, order, sent, owner):
    for _ in range(2):
        await courier_says(client, order, "delivery_failed")
        await tool(client, "reschedule-delivery", action="reattempt")
        await delivery.poll()
    await courier_says(client, order, "delivery_failed")
    assert names(sent).count("dakiya_delivery_failed") == 2
    assert sent.templates[-1][2][0] == "ndr_last_attempt"


async def test_rto_goes_to_a_human(client, order, sent, owner):
    await courier_says(client, order, "returning")
    assert sent.contacts[-2]["tags"] == ["rto"]
    assert sent.templates[-1][2][0] == "rto"


async def test_reschedule_without_a_failed_delivery_does_nothing(client, order, sent):
    before = len(sent.contacts)
    body = await tool(client, "reschedule-delivery", action="reattempt")
    assert body["ok"] is False and len(sent.contacts) == before


# ---------- returns ----------
async def test_return_needs_delivery_first(client, order):
    body = await tool(client, "return-request", reason="damaged", has_photo=True)
    assert body == {"eligible": False, "why": "not_delivered", "reply": body["reply"]}


async def test_damaged_return_asks_for_photo_then_goes_to_the_team(client, order, sent, owner, mongo):
    await courier_says(client, order, "delivered")

    body = await tool(client, "return-request", reason="damaged")
    assert body["eligible"] and body["need_photo"]
    assert sent.contacts[-1]["tags"] == ["return-request"]
    assert sent.contacts[-1]["fields"]["ticket_status"] == "return_photo_pending"
    assert OWNER not in [t[0] for t in sent.templates]  # nothing for a human to look at yet

    body = await tool(client, "return-request", reason="damaged", has_photo=True, note="Plate toot gayi")
    assert body["eligible"] and not body["need_photo"]
    assert sent.templates[-1][:2] == (OWNER, "dakiya_owner_alert")
    assert sent.templates[-1][2][0] == "damaged_item" and "Plate toot gayi" in sent.templates[-1][2][3]
    assert await mongo.dakiya.tickets.count_documents({"kind": "return", "status": "open"}) == 1


@pytest.mark.parametrize("photo, expected", [(False, "Photo ka intezaar"), (True, "Team aapki request")])
async def test_return_followup_after_24_hours(client, order, sent, clock, photo, expected):
    await courier_says(client, order, "delivered")
    await tool(client, "return-request", reason="wrong_item", has_photo=photo)
    await run_after(clock, minutes=1440)
    update = [t for t in sent.templates if t[1] == "dakiya_return_update"]
    assert len(update) == 1 and expected in update[0][2][2]


async def test_changed_mind_is_exchange_only_and_old_delivery_is_too_late(client, order, sent, mongo):
    await courier_says(client, order, "delivered")
    assert (await tool(client, "return-request", reason="changed_mind"))["why"] == "exchange_only"

    await mongo.dakiya.shipments.update_one({}, {"$set": {"updated_at": now() - timedelta(days=8)}})
    assert (await tool(client, "return-request", reason="damaged", has_photo=True))["why"] == "window_over"
    assert "return-request" not in [tag for c in sent.contacts for tag in c["tags"]]


# ---------- closing a case ----------
async def test_resolve_closes_tickets_stops_followups_and_tells_the_customer(client, order, sent, clock, mongo):
    await courier_says(client, order, "delivered")
    await tool(client, "return-request", reason="damaged", has_photo=True)

    body = await tool(client, "resolve", order_no=order, outcome="Return approve ho gaya. Refund 5-7 din mein.")
    assert body == {"resolved": 2}  # the return and the escalation it raised
    assert sent.contacts[-1] == {"phone": PHONE, "fields": {"ticket_status": "resolved"}, "tags": ["resolved"]}
    assert sent.templates[-1] == (PHONE, "dakiya_return_update", ["Asha", order, "Return approve ho gaya. Refund 5-7 din mein."])
    assert await mongo.dakiya.tickets.count_documents({"status": "open"}) == 0

    before = len(sent.templates)
    await run_after(clock, days=3)
    assert names(sent)[before:] == ["dakiya_feedback"]  # no return reminder after the case is closed
    assert (await tool(client, "resolve"))["resolved"] == 0


# ---------- these tools are as private as order-status ----------
@pytest.mark.parametrize("path, body", [
    ("reschedule-delivery", {"action": "reattempt"}),
    ("return-request", {"reason": "damaged", "has_photo": True}),
])
async def test_another_customer_cannot_act_on_this_order(client, order, sent, mongo, path, body):
    await courier_says(client, order, "delivery_failed")
    before = (len(sent.contacts), len(sent.templates))
    for extra in ({}, {"order_no": order}):
        r = await client.post(f"/tools/{path}", json={"phone": OTHER_PHONE, **body, **extra}, headers=KEY)
        assert r.json()["found"] is False and order not in r.text
    assert (len(sent.contacts), len(sent.templates)) == before
    assert (await mongo.dakiya.tickets.find_one({"kind": "ndr"})).get("responded") is False


@pytest.mark.parametrize("path", ["reschedule-delivery", "return-request", "resolve"])
async def test_new_tools_need_the_key(client, path):
    r = await client.post(f"/tools/{path}", json={"phone": PHONE, "action": "reattempt", "reason": "damaged"})
    assert r.status_code == 401


async def test_reschedule_without_an_action_is_a_plain_reattempt_not_an_error(client, order, sent, clock, owner):
    """A voice agent left `action` out once and got a 422, which is silence on a call."""
    await courier_says(client, order, "delivery_failed")
    body = await tool(client, "reschedule-delivery", preferred_date="kal shaam tak bhijwa dena, main thoda bahar hoon " * 3)
    assert body["ok"] is True
    assert sent.contacts[-1]["fields"]["ticket_status"] == "reattempt_requested"
