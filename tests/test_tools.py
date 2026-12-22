import pytest

from app import delhivery

from .conftest import TOOL_KEY
from .helpers import OTHER_PHONE, PHONE, make_order

KEY = {"X-Tool-Key": TOOL_KEY}


@pytest.fixture
async def two_customers(mongo):
    """KI-1001 belongs to PHONE, KI-2002 belongs to OTHER_PHONE."""
    await mongo.orders.insert_many([make_order(), make_order("KI-2002", f"+{OTHER_PHONE}", "order_TEST2")])


async def order_status(client, **params) -> dict:
    r = await client.get("/tools/order-status", params=params, headers=KEY)
    assert r.status_code == 200
    return r.json()


def order_numbers(body: dict) -> list[str]:
    return [o["order_no"] for o in body.get("orders", [])]


# ---------- auth ----------
@pytest.mark.parametrize("headers", [{}, {"X-Tool-Key": ""}, {"X-Tool-Key": "wrong"}])
async def test_tools_without_the_right_key_get_401(client, two_customers, sent, headers):
    r = await client.get("/tools/order-status", params={"phone": PHONE}, headers=headers)
    assert r.status_code == 401
    assert "KI-1001" not in r.text

    r = await client.post("/tools/escalate", headers=headers,
                          json={"phone": PHONE, "reason": "angry_customer", "summary": "x"})
    assert r.status_code == 401
    assert sent.contacts == []


# ---------- a customer sees their own orders ----------
@pytest.mark.parametrize("phone", [PHONE, "9876543210", "+91 98765 43210"])
async def test_customer_sees_only_their_own_orders(client, two_customers, phone):
    assert order_numbers(await order_status(client, phone=phone)) == ["KI-1001"]


async def test_customer_can_ask_by_their_own_order_number(client, two_customers):
    assert order_numbers(await order_status(client, phone=PHONE, order_no="KI-1001")) == ["KI-1001"]


async def test_tracking_is_included_but_address_is_not(client, mongo, monkeypatch):
    async def fake_track(awb):
        return {"awb": awb, "status": "In Transit"}
    monkeypatch.setattr(delhivery, "track", fake_track)
    order = make_order(awb="AWB1", email="asha@example.com")
    order["shippingAddress"]["line1"] = "12 MG Road"
    await mongo.orders.insert_one(order)

    body = await order_status(client, phone=PHONE)
    assert body["orders"][0]["tracking"]["status"] == "In Transit"
    assert "MG Road" not in str(body) and "asha@example.com" not in str(body)


# ---------- and never anybody else's ----------
async def test_other_customers_order_number_is_not_found(client, two_customers):
    body = await order_status(client, phone=PHONE, order_no="KI-2002")
    assert body["found"] is False
    assert "KI-2002" not in str(body)


async def test_unknown_phone_finds_nothing(client, two_customers):
    assert (await order_status(client, phone="9000000000"))["found"] is False


@pytest.mark.parametrize("phone", ["", "unknown"])
async def test_invalid_phone_cannot_read_an_order_that_has_no_phone(client, mongo, phone):
    """Both phones normalise to None, and None == None must not count as a match."""
    await mongo.orders.insert_one(make_order("KI-3003", phone=None))
    assert (await order_status(client, phone=phone, order_no="KI-3003"))["found"] is False


async def test_foreign_number_with_same_last_10_digits_finds_nothing(client, two_customers):
    """The lookup matches on the last 10 digits, so +44 9876543210 must not see +91 9876543210."""
    assert (await order_status(client, phone="+449876543210"))["found"] is False


# ---------- flat fields for the Kipps Flow API node ----------
async def test_flat_reply_for_flow_node(client, mongo, monkeypatch):
    async def fake_track(awb):
        return {"awb": awb, "status": "In Transit", "location": "Jaipur", "tracking_url": "https://t/x"}
    monkeypatch.setattr(delhivery, "track", fake_track)
    await mongo.orders.insert_one(make_order(awb="AWB1", paymentStatus="paid"))
    body = await order_status(client, phone=PHONE)
    assert body["latest_order_no"] == "KI-1001"
    assert body["latest_status"] == "in_transit"
    assert "Jaipur" in body["reply"] and "KI-1001" in body["reply"]


async def test_not_found_has_reply_text(client, two_customers):
    body = await order_status(client, phone="9000000000")
    assert body["found"] is False and body["reply"]


# ---------- the call must prove which customer is chatting (VERIFY_SENDER) ----------
@pytest.fixture
def tokens(settings, monkeypatch):
    """Turns the sender check on and returns the function that makes a customer's token."""
    from app.sender import sender_token
    monkeypatch.setattr(settings, "verify_sender", True)
    monkeypatch.setattr(settings, "sender_token_secret", "test-sender-secret")
    return sender_token


@pytest.mark.parametrize("sep", [".", " ", ":"])
async def test_the_customer_with_their_own_token_gets_their_order(client, two_customers, tokens, sep):
    body = await order_status(client, phone=f"{PHONE}{sep}{tokens(PHONE)}")
    assert order_numbers(body) == ["KI-1001"]


async def test_another_number_with_my_token_gets_nothing(client, two_customers, sent, tokens):
    """The attack: a customer tells the AI "my number is <someone else's>". The AI only has MY token."""
    for phone in (OTHER_PHONE, f"{OTHER_PHONE}.{tokens(PHONE)}", f"{OTHER_PHONE}.{'0' * 16}"):
        body = await order_status(client, phone=phone)
        assert body["found"] is False and body["verified"] is False and "KI-2002" not in str(body)

    stolen = f"{OTHER_PHONE}.{tokens(PHONE)}"
    for path, extra in (("escalate", {"reason": "angry_customer", "summary": "x"}),
                        ("reschedule-delivery", {"action": "reattempt"}),
                        ("return-request", {"reason": "damaged"})):
        r = await client.post(f"/tools/{path}", headers=KEY, json={"phone": stolen, **extra})
        assert r.json()["verified"] is False
    assert sent.contacts == [] and sent.templates == []


async def test_sender_check_without_a_secret_refuses_everyone(client, two_customers, tokens, settings, monkeypatch):
    token = tokens(PHONE)
    monkeypatch.setattr(settings, "sender_token_secret", "")
    assert (await order_status(client, phone=f"{PHONE}.{token}"))["verified"] is False
