import hashlib
import hmac
import json

import httpx

from .conftest import WEBHOOK_SECRET

RZP_ORDER = "order_TEST1"
PHONE = "919876543210"
OTHER_PHONE = "919123456789"


def make_order(number="KI-1001", phone="+91 98765-43210", rzp_order_id=RZP_ORDER, **extra) -> dict:
    """An order in the shape the store saves it (default F_* field names)."""
    return {
        "orderNumber": number, "shippingAddress": {"name": "Asha", "phone": phone},
        "paymentStatus": "pending", "razorpayOrderId": rzp_order_id, "totalAmount": 499,
        "status": "created", **extra,
    }


def razorpay_body(event: str, rzp_order_id: str = RZP_ORDER, contact: str = f"+{PHONE}") -> bytes:
    return json.dumps({"event": event, "payload": {"payment": {"entity": {
        "id": "pay_1", "order_id": rzp_order_id, "contact": contact, "error_description": "Bank declined",
    }}}}).encode()


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def send_webhook(client: httpx.AsyncClient, event: str) -> None:
    """Post a correctly signed Razorpay webhook."""
    body = razorpay_body(event)
    r = await client.post("/webhooks/razorpay", content=body, headers={"X-Razorpay-Signature": sign(body)})
    assert r.status_code == 200
