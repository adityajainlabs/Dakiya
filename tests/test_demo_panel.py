"""The demo panel (shop packing desk + mock courier) and what the WhatsApp agent sees because of it."""
import pytest

from app import delhivery, mock_delhivery

from .conftest import TOOL_KEY
from .helpers import PHONE, make_order

SEED = {"name": "Asha", "phone": "98765 43210", "product_id": "warli"}


async def seed(client) -> str:
    r = await client.post("/demo-panel/seed-order", json=SEED)
    assert r.status_code == 200
    return r.json()["order_no"]


async def shipped(client) -> str:
    number = await seed(client)
    assert (await client.post(f"/demo-panel/orders/{number}/ship")).status_code == 200
    return number


async def agent_view(client) -> dict:
    """What the Kipps agent gets when this customer asks where the order is."""
    r = await client.get("/tools/order-status", params={"phone": PHONE}, headers={"X-Tool-Key": TOOL_KEY})
    return r.json()


# ---------- packing desk ----------
async def test_seeded_order_is_paid_and_waits_to_be_packed(client):
    number = await seed(client)
    body = await agent_view(client)
    assert (body["latest_order_no"], body["latest_status"]) == (number, "processing")

    listed = (await client.get("/demo-panel/orders")).json()["orders"]
    assert [(o["order_no"], o["payment_status"], o["awb"]) for o in listed] == [(number, "paid", None)]
    assert listed[0]["agent_reply"] == body["reply"]
    assert PHONE not in str(listed)  # the list shows only the last 4 digits


async def test_shipping_gives_an_awb_and_the_agent_sees_it_in_transit(client):
    number = await shipped(client)
    body = await agent_view(client)
    assert body["latest_status"] == "in_transit"
    assert body["orders"][0]["tracking"]["awb"].startswith("DKY")
    assert number in body["reply"] and "Jaipur" in body["reply"]


async def test_unpaid_order_cannot_be_shipped(client, mongo):
    await mongo.orders.insert_one(make_order(source="dakiya-demo-store"))
    r = await client.post("/demo-panel/orders/KI-1001/ship")
    assert r.status_code == 409
    assert (await mongo.orders.find_one({}))  .get("awb") is None


async def test_order_cannot_be_shipped_twice(client):
    number = await shipped(client)
    assert (await client.post(f"/demo-panel/orders/{number}/ship")).status_code == 409


# ---------- courier ----------
@pytest.mark.parametrize("stage", ["out_for_delivery", "delivery_failed", "delivered", "returning", "in_transit"])
async def test_each_courier_stage_reaches_the_agent(client, stage):
    number = await shipped(client)
    r = await client.post(f"/demo-panel/orders/{number}/stage", json={"stage": stage})
    assert r.status_code == 200
    body = await agent_view(client)
    assert body["latest_status"] == stage
    assert number in body["reply"]


async def test_delivered_also_closes_the_order_in_the_shop(client, mongo):
    number = await shipped(client)
    await client.post(f"/demo-panel/orders/{number}/stage", json={"stage": "delivered"})
    assert (await mongo.orders.find_one({"orderNumber": number}))["status"] == "delivered"


async def test_stage_needs_a_shipped_order_and_a_known_stage(client):
    number = await seed(client)
    assert (await client.post(f"/demo-panel/orders/{number}/stage", json={"stage": "delivered"})).status_code == 409
    await client.post(f"/demo-panel/orders/{number}/ship")
    assert (await client.post(f"/demo-panel/orders/{number}/stage", json={"stage": "teleported"})).status_code == 422


# ---------- safety ----------
async def test_panel_never_touches_an_order_the_demo_shop_did_not_create(client, mongo):
    await mongo.orders.insert_one(make_order(paymentStatus="paid"))  # a real store's order: no `source`
    assert (await client.post("/demo-panel/orders/KI-1001/ship")).status_code == 404
    assert (await client.get("/demo-panel/orders")).json()["orders"] == []
    assert (await mongo.orders.find_one({})).get("awb") is None


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Forwarded-Host", "CF-Connecting-IP"])
async def test_panel_is_closed_when_reached_through_a_tunnel(client, mongo, header):
    """ngrok and friends connect from 127.0.0.1 but always add a forwarding header."""
    for method, path in (("GET", "/demo-panel"), ("GET", "/demo-panel/orders"), ("POST", "/demo-panel/seed-order")):
        r = await client.request(method, path, headers={header: "203.0.113.9"}, json=SEED)
        assert r.status_code == 403
    assert await mongo.orders.count_documents({}) == 0


async def test_seed_rejects_a_bad_phone_or_product(client, mongo):
    assert (await client.post("/demo-panel/seed-order", json={**SEED, "phone": "12345"})).status_code == 400
    assert (await client.post("/demo-panel/seed-order", json={**SEED, "product_id": "nope"})).status_code == 404
    assert await mongo.orders.count_documents({}) == 0


# ---------- mock Delhivery API ----------
async def test_mock_api_has_delhiverys_shape_and_no_customer_data(client):
    await shipped(client)
    awb = (await agent_view(client))["orders"][0]["tracking"]["awb"]
    await mock_delhivery.set_stage(awb, "out_for_delivery")

    body = (await client.get("/mock-delhivery/api/v1/packages/json/", params={"waybill": awb})).json()
    shipment = body["ShipmentData"][0]["Shipment"]
    assert shipment["Status"]["Status"] == "Dispatched"
    assert [s["ScanDetail"]["Scan"] for s in shipment["Scans"]] == ["In Transit", "Dispatched"]
    assert "Asha" not in str(body) and PHONE[-10:] not in str(body)


async def test_unknown_awb_is_empty_like_delhivery(client):
    body = (await client.get("/mock-delhivery/api/v1/packages/json/", params={"waybill": "NOPE"})).json()
    assert body == {"ShipmentData": []}
    assert await delhivery.track("NOPE") is None


# ---------- reading Delhivery's words ----------
@pytest.mark.parametrize("status, status_type, instructions, state", [
    ("In Transit", "UD", "Shipment picked up", "in_transit"),
    ("Dispatched", "UD", "Out for delivery", "out_for_delivery"),
    ("Pending", "UD", "Delivery attempt failed: consignee unavailable", "delivery_failed"),
    ("Undelivered", "UD", None, "delivery_failed"),
    ("Delivered", "DL", None, "delivered"),
    ("In Transit", "RT", "Returning to origin (RTO)", "returning"),
    (None, None, None, None),
])
def test_state_of(status, status_type, instructions, state):
    assert delhivery.state_of(status, status_type, instructions) == state
