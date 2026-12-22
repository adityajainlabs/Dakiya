"""The demo shop: order creation, and the signature check that decides whether an order is paid."""
import hashlib
import hmac
import json

import httpx
import pytest

from app import config, razorpay, store

from .helpers import PHONE, RZP_ORDER, make_order

KEY_ID = "rzp_test_abc"
KEY_SECRET = "test-key-secret"
BUY = {"product_id": "warli", "amount": 79900, "name": "Asha", "phone": "98765 43210"}


@pytest.fixture(autouse=True)
def rzp_test_keys(settings, monkeypatch):
    monkeypatch.setattr(settings, "razorpay_key_id", KEY_ID)
    monkeypatch.setattr(settings, "razorpay_key_secret", KEY_SECRET)


@pytest.fixture(autouse=True)
def rzp_requests(monkeypatch):
    """Fake Razorpay "create order" API. Records the JSON bodies it receives."""
    requests = []

    def reply(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("POST", "/v1/orders")
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(200, json={"id": RZP_ORDER, "amount": body["amount"], "currency": body["currency"]})

    monkeypatch.setattr(razorpay, "_client", lambda: httpx.AsyncClient(
        base_url="https://razorpay.test/v1", transport=httpx.MockTransport(reply)))
    return requests


def signed(order_id=RZP_ORDER, payment_id="pay_1", secret=KEY_SECRET) -> dict:
    """What Razorpay Checkout gives the browser after a successful payment."""
    signature = hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return {"razorpay_order_id": order_id, "razorpay_payment_id": payment_id, "razorpay_signature": signature}


async def payment_status() -> str:
    return (await store.by_rzp_order_id(RZP_ORDER)).payment_status


# ---------- page ----------
async def test_page_has_products_and_demo_phone_but_no_secret(client, settings, monkeypatch):
    monkeypatch.setattr(settings, "demo_phone", PHONE)
    r = await client.get("/demo-store")
    assert r.status_code == 200
    assert "Warli Village Wall Art" in r.text and PHONE in r.text
    assert KEY_SECRET not in r.text


# ---------- create-order ----------
async def test_create_order_saves_a_pending_order_dakiya_can_read(client, rzp_requests):
    r = await client.post("/demo-store/create-order", json=BUY)
    assert r.status_code == 200
    body = r.json()
    assert (body["order_id"], body["amount"], body["currency"], body["key_id"]) == (RZP_ORDER, 79900, "INR", KEY_ID)
    assert KEY_SECRET not in r.text
    assert rzp_requests[0]["amount"] == 79900
    assert rzp_requests[0]["payment"]["capture"] == "automatic"

    order = await store.by_rzp_order_id(RZP_ORDER)
    assert (order.number, order.customer_name, order.phone) == (body["order_number"], "Asha", PHONE)
    assert (order.payment_status, order.amount) == ("pending", 799)


async def test_order_uses_the_configured_field_names(client, mongo, settings, monkeypatch):
    monkeypatch.setattr(settings, "f_customer_phone", "customer.contact.mobile")
    monkeypatch.setattr(settings, "f_payment_status", "pay_state")
    await client.post("/demo-store/create-order", json=BUY)
    doc = await mongo.orders.find_one({})
    assert doc["customer"]["contact"]["mobile"] == PHONE and doc["pay_state"] == "pending"


@pytest.mark.parametrize("change, status", [
    pytest.param({"amount": 99}, 422, id="below-100-paise"),
    pytest.param({"amount": 0}, 422, id="zero"),
    pytest.param({"amount": -500}, 422, id="negative"),
    pytest.param({"amount": None}, 422, id="no-amount"),
    pytest.param({"amount": 100}, 400, id="price-changed-in-browser"),
    pytest.param({"product_id": "nope"}, 404, id="unknown-product"),
    pytest.param({"name": "  "}, 400, id="blank-name"),
    pytest.param({"phone": "12345"}, 400, id="short-phone"),
    pytest.param({"phone": "+44 7911 123456"}, 400, id="foreign-phone"),
])
async def test_bad_order_is_rejected_and_saves_nothing(client, mongo, rzp_requests, change, status):
    r = await client.post("/demo-store/create-order", json=BUY | change)
    assert r.status_code == status
    assert rzp_requests == []
    assert await mongo.orders.count_documents({}) == 0


async def test_razorpay_error_gives_502_and_saves_nothing(client, mongo, monkeypatch):
    monkeypatch.setattr(razorpay, "_client", lambda: httpx.AsyncClient(
        base_url="https://razorpay.test/v1", transport=httpx.MockTransport(lambda _: httpx.Response(401))))
    assert (await client.post("/demo-store/create-order", json=BUY)).status_code == 502
    assert await mongo.orders.count_documents({}) == 0


@pytest.mark.parametrize("key_id", ["", "rzp_live_abc"])
async def test_shop_refuses_anything_but_test_keys(client, settings, monkeypatch, rzp_requests, key_id):
    monkeypatch.setattr(settings, "razorpay_key_id", key_id)
    assert (await client.post("/demo-store/create-order", json=BUY)).status_code == 503
    assert (await client.post("/demo-store/verify-payment", json=signed())).status_code == 503
    assert rzp_requests == []


# ---------- verify-payment ----------
async def test_good_signature_marks_the_order_paid(client):
    await client.post("/demo-store/create-order", json=BUY)
    r = await client.post("/demo-store/verify-payment", json=signed())
    assert r.status_code == 200 and r.json() == {"paid": True}
    assert await payment_status() == "paid"


@pytest.mark.parametrize("body", [
    pytest.param(signed() | {"razorpay_signature": "0" * 64}, id="wrong"),
    pytest.param(signed() | {"razorpay_signature": "é"}, id="not-ascii"),
    pytest.param(signed(secret="other-secret"), id="other-secret"),
    pytest.param(signed() | {"razorpay_payment_id": "pay_2"}, id="other-payment"),
    pytest.param(signed("order_CHEAP") | {"razorpay_order_id": RZP_ORDER}, id="other-order"),
    pytest.param({}, id="empty"),
    *[pytest.param({k: v for k, v in signed().items() if k != f}, id=f"no-{f}") for f in signed()],
    *[pytest.param(signed() | {f: ""}, id=f"blank-{f}") for f in signed()],
])
async def test_bad_signature_gives_400_and_order_stays_pending(client, body):
    await client.post("/demo-store/create-order", json=BUY)
    r = await client.post("/demo-store/verify-payment", json=body)
    assert r.status_code == 400
    assert await payment_status() == "pending"


def test_empty_key_secret_never_verifies(settings, monkeypatch):
    monkeypatch.setattr(config.get_settings(), "razorpay_key_secret", "")
    s = signed(secret="")
    assert not razorpay.verify_checkout(s["razorpay_order_id"], s["razorpay_payment_id"], s["razorpay_signature"])


async def test_order_the_demo_shop_did_not_create_is_never_changed(client, mongo):
    await mongo.orders.insert_one(make_order())
    assert (await client.post("/demo-store/verify-payment", json=signed())).status_code == 404
    assert await payment_status() == "pending"
