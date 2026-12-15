import json

from fastapi import APIRouter, HTTPException, Request

from .. import razorpay
from ..db import log_event
from ..flows import payment

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/razorpay")
async def razorpay_webhook(req: Request):
    raw = await req.body()
    if not razorpay.verify_webhook(raw, req.headers.get("X-Razorpay-Signature", "")):
        raise HTTPException(400, "invalid signature")
    event = json.loads(raw)
    name = event.get("event", "")
    payload = event.get("payload", {})
    pay = (payload.get("payment") or {}).get("entity") or {}

    if name == "payment.failed":
        await payment.on_payment_failed(pay)
    elif name in ("payment.captured", "order.paid"):
        order_id = pay.get("order_id") or ((payload.get("order") or {}).get("entity") or {}).get("id")
        await payment.on_payment_success(order_id, pay.get("contact"))
    else:
        await log_event("razorpay_ignored", None, event=name)
    return {"ok": True}
