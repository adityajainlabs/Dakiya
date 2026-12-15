import logging
import re
from datetime import datetime, timezone
from typing import Any

log = logging.getLogger("dakiya")


def now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_phone(raw: str | None) -> str | None:
    """Return an Indian mobile as 91XXXXXXXXXX (digits only), or None."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if len(digits) == 10:
        return "91" + digits
    if len(digits) == 11 and digits.startswith("0"):
        return "91" + digits[1:]
    if len(digits) == 12 and digits.startswith("91"):
        return digits
    return digits or None


def get_path(doc: dict, path: str, default: Any = None) -> Any:
    """Read a nested value with dot notation, e.g. 'shippingAddress.phone'."""
    cur: Any = doc
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur
