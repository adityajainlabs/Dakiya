import hashlib
import hmac
import time

import httpx

from .config import get_settings


def verify_webhook(raw_body: bytes, signature: str) -> bool:
    secret = get_settings().razorpay_webhook_secret.encode()
    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def _client() -> httpx.AsyncClient:
    s = get_settings()
    return httpx.AsyncClient(
        base_url="https://api.razorpay.com/v1", auth=(s.razorpay_key_id, s.razorpay_key_secret), timeout=20
    )


async def order_is_paid(rzp_order_id: str) -> bool:
    """True if any payment on this Razorpay order is captured (customer retried and paid)."""
    async with _client() as c:
        r = await c.get(f"/orders/{rzp_order_id}/payments")
        r.raise_for_status()
        return any(p.get("status") == "captured" for p in r.json().get("items", []))


async def create_payment_link(amount_rupees: float, order_number: str, name: str, phone: str) -> str:
    async with _client() as c:
        r = await c.post(
            "/payment_links",
            json={
                "amount": int(round(float(amount_rupees) * 100)),
                "currency": "INR",
                "description": f"Order {order_number}",
                "reference_id": f"{order_number}-{int(time.time())}",
                "customer": {"name": name, "contact": f"+{phone}"},
                "notify": {"sms": False, "email": False},
                "expire_by": int(time.time()) + 24 * 3600,
                "notes": {"order_number": order_number, "source": "dakiya"},
            },
        )
        r.raise_for_status()
        return r.json()["short_url"]
