"""Demo storefront with Razorpay Standard Checkout (TEST mode only).

  Buy -> POST create-order  (Razorpay order + pending order in the store DB)
      -> Razorpay Checkout opens in the browser
      -> success: POST verify-payment (signature check, then mark the order paid)
      -> failure: the page shows the error. Dakiya hears about it from the Razorpay webhook.
"""
import json
import re
from dataclasses import asdict
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .. import razorpay
from ..config import get_settings
from ..utils import log, normalize_phone
from . import orders
from .products import PRODUCTS

router = APIRouter(prefix="/demo-store", tags=["demo-store"])
PAGE = Path(__file__).with_name("page.html")


def require_test_mode() -> None:
    """This page is public and only for the demo, so it must never take real money."""
    s = get_settings()
    if not s.razorpay_key_id.startswith("rzp_test_") or not s.razorpay_key_secret:
        raise HTTPException(503, "Demo store needs Razorpay TEST mode keys in .env")


@router.get("", response_class=HTMLResponse)
async def page() -> str:
    data = {"phone": get_settings().demo_phone, "products": [asdict(p) for p in PRODUCTS.values()]}
    # Escape "<" so that no value can close the <script> tag it is placed in
    return PAGE.read_text(encoding="utf-8").replace("__DATA__", json.dumps(data).replace("<", "\\u003c"))


def indian_mobile(raw: str) -> str:
    phone = normalize_phone(raw) or ""
    if not re.fullmatch(r"91[6-9]\d{9}", phone):
        raise HTTPException(400, "Enter a valid 10-digit Indian mobile number")
    return phone


class CreateOrderIn(BaseModel):
    product_id: str
    amount: int = Field(ge=100)  # paise. Razorpay's minimum is 100 (1 rupee)
    name: str = Field(min_length=1, max_length=80)
    phone: str


@router.post("/create-order", dependencies=[Depends(require_test_mode)])
async def create_order(body: CreateOrderIn):
    product = PRODUCTS.get(body.product_id)
    if not product:
        raise HTTPException(404, "Unknown product")
    if body.amount != product.amount:  # the price shown in the browser can be edited, so never trust it
        raise HTTPException(400, "Amount does not match the product price")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Enter your name")
    phone = indian_mobile(body.phone)

    number = orders.new_order_number()
    try:
        rzp = await razorpay.create_order(product.amount, number)
    except httpx.HTTPError as e:
        log.warning("demo store: Razorpay order failed: %s", e)
        raise HTTPException(502, "Razorpay could not create the order. Check the test keys and try again.")
    await orders.insert_pending(number, name, phone, product.amount, rzp["id"], product.name)
    return {
        "order_id": rzp["id"], "amount": rzp["amount"], "currency": rzp["currency"],
        "key_id": get_settings().razorpay_key_id,  # public by design. The key SECRET never leaves the server
        "order_number": number, "contact": f"+{phone}",
    }


class VerifyIn(BaseModel):
    """Optional here, so that a missing field gives our 400 and not FastAPI's 422."""
    razorpay_order_id: str | None = None
    razorpay_payment_id: str | None = None
    razorpay_signature: str | None = None


@router.post("/verify-payment", dependencies=[Depends(require_test_mode)])
async def verify_payment(body: VerifyIn):
    order_id, payment_id, signature = body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature
    if not (order_id and payment_id and signature):
        raise HTTPException(400, "Missing payment details")
    if not razorpay.verify_checkout(order_id, payment_id, signature):
        raise HTTPException(400, "Payment signature does not match")
    if not await orders.mark_paid(order_id):
        raise HTTPException(404, "Order not found")
    return {"paid": True}
