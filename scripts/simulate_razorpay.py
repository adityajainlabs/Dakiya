"""Send a correctly signed fake Razorpay webhook to your local Dakiya server.
Useful for testing without making real failed payments.

    python -m scripts.simulate_razorpay failed  order_TEST123 919XXXXXXXXX
    python -m scripts.simulate_razorpay captured order_TEST123 919XXXXXXXXX
"""
import hashlib
import hmac
import json
import sys

import httpx

from app.config import get_settings

URL = "http://localhost:8000/webhooks/razorpay"


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return
    kind, order_id, phone = sys.argv[1:4]
    event = {"failed": "payment.failed", "captured": "payment.captured"}[kind]
    body = json.dumps({
        "event": event,
        "payload": {"payment": {"entity": {
            "id": "pay_SIM", "order_id": order_id, "contact": f"+{phone}",
            "status": kind, "error_description": "Payment was not completed (simulated)",
        }}},
    }).encode()
    sig = hmac.new(get_settings().razorpay_webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    r = httpx.post(URL, content=body, headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})
    print(r.status_code, r.text)


if __name__ == "__main__":
    main()
