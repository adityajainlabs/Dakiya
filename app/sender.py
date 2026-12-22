"""Proof that a tool call really comes from this customer's own WhatsApp chat.

The problem (checked live): Kipps does not tell an API Function who is chatting. The AI fills in `phone`,
and an AI can be talked into passing somebody else's number.

The fix: every contact gets a custom field `dakiya_token` = HMAC(secret, phone), written by Dakiya when it
saves the contact. The agent instructions contain `{{phone_number}}.{{dakiya_token}}`; Kipps fills both in
from the contact that is chatting, so the AI only ever sees ITS customer's token and passes "phone.token".
A customer can make the AI send another number, but not that number's token, so the check below fails.
It is a local HMAC compare: no call to Kipps, so the tool stays fast.
"""
import hashlib
import hmac
import re

from .config import get_settings
from .utils import normalize_phone

TOKEN_FIELD = "dakiya_token"
_WITH_TOKEN = re.compile(r"\s*(.*?)[\s.:|/_-]+([0-9a-f]{16})\s*", re.I)


def sender_token(phone: str) -> str:
    secret = get_settings().sender_token_secret.encode()
    return hmac.new(secret, phone.encode(), hashlib.sha256).hexdigest()[:16]


def split_sender(raw: str | None) -> tuple[str | None, str]:
    """'919876543210.ab12...' -> ('919876543210', 'ab12...'). Without a token the second part is ''."""
    m = _WITH_TOKEN.fullmatch(raw or "")
    phone, token = (m.group(1), m.group(2).lower()) if m else (raw, "")
    return normalize_phone(phone), token


def is_sender(phone: str | None, token: str) -> bool:
    s = get_settings()
    if not s.verify_sender:
        return True
    if not (phone and token and s.sender_token_secret):  # no secret set: refuse, never "anyone passes"
        return False
    return hmac.compare_digest(token, sender_token(phone))
