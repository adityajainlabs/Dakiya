import hashlib
import hmac
import time

import httpx

from .config import get_settings


def verify_webhook(raw_body: bytes, signature: str) -> bool:
    secret = get_settings().razorpay_webhook_secret.encode()
    if not secret:
        return False  # with an empty secret anybody could sign a fake "payment captured" webhook
    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), (signature or "").encode())


def verify_checkout(rzp_order_id: str, payment_id: str, signature: str) -> bool:
    """Checkout signs "order_id|payment_id" with the KEY secret (webhooks use the WEBHOOK secret)."""
    secret = get_settings().razorpay_key_secret.encode()
    if not secret:
        return False  # with an empty secret anybody could make a valid signature
    expected = hmac.new(secret, f"{rzp_order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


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


async def create_order(amount_paise: int, receipt: str) -> dict:
    """Create a Razorpay order. The browser needs its id to open Checkout."""
    async with _client() as c:
        r = await c.post(
            "/orders",
            json={
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt,
                "notes": {"order_number": receipt, "source": "dakiya-demo-store"},
                # Capture automatically: order_is_paid() counts only captured payments as paid.
                "payment": {
                    "capture": "automatic",
                    "capture_options": {"automatic_expiry_period": 12, "refund_speed": "normal"},
                },
            },
        )
        r.raise_for_status()
        return r.json()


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
