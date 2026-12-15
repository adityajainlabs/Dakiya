"""Milestone 1: send yourself a WhatsApp template through Kipps.
Set DRY_RUN=false in .env first.

    python -m scripts.send_test_template 919XXXXXXXXX dakiya_payment_issue "Aditya" "KI-1001" "https://example.com"
"""
import asyncio
import json
import sys

from app.kipps import kipps
from app.utils import normalize_phone


async def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return
    phone, template, params = normalize_phone(sys.argv[1]), sys.argv[2], sys.argv[3:]
    print(json.dumps(await kipps().send_template(phone, template, params), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
