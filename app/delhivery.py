import httpx

from . import mock_delhivery
from .config import get_settings

# Words in Delhivery's status/instructions that mean "the courier tried and could not deliver".
# VERIFY against real NDR responses once we have a Delhivery account.
_FAILED_WORDS = ("undelivered", "attempt failed", "consignee unavailable", "refused", "failed")


def state_of(status: str | None, status_type: str | None = None, instructions: str | None = None) -> str | None:
    """Turn Delhivery's free text into one word Dakiya can branch on.
    in_transit | out_for_delivery | delivery_failed | delivered | returning, or None if there is no status."""
    st, ins = (status or "").lower(), (instructions or "").lower()
    if status_type == "DL" or st == "delivered":
        return "delivered"
    if status_type == "RT" or "rto" in st:
        return "returning"
    if any(w in f"{st} {ins}" for w in _FAILED_WORDS):
        return "delivery_failed"
    if st == "dispatched" or "out for delivery" in ins:
        return "out_for_delivery"
    return "in_transit" if st else None


async def _fetch(awb: str) -> dict:
    s = get_settings()
    if s.use_mock_courier:
        return await mock_delhivery.raw(awb)
    async with httpx.AsyncClient(base_url=s.delhivery_base_url, timeout=20) as c:
        r = await c.get(
            "/api/v1/packages/json/",
            params={"waybill": awb},
            headers={"Authorization": f"Token {s.delhivery_token}"},
        )
        r.raise_for_status()
        return r.json()


async def track(awb: str) -> dict | None:
    """Return a small, agent-friendly summary of a Delhivery shipment."""
    data = (await _fetch(awb)).get("ShipmentData") or []
    if not data:
        return None
    sh = data[0].get("Shipment", {})
    st = sh.get("Status", {}) or {}
    scans = sh.get("Scans") or []
    last = (scans[-1].get("ScanDetail") if scans else {}) or {}
    mock = get_settings().use_mock_courier
    return {
        "awb": awb,
        "state": state_of(st.get("Status"), st.get("StatusType"), st.get("Instructions")),
        "status": st.get("Status"),            # e.g. In Transit, Dispatched, Delivered, Pending
        "status_type": st.get("StatusType"),   # e.g. UD, DL, RT
        "location": st.get("StatusLocation") or last.get("ScannedLocation"),
        "updated_at": st.get("StatusDateTime"),
        "instructions": st.get("Instructions"),
        "expected_delivery": sh.get("ExpectedDeliveryDate") or sh.get("PromisedDeliveryDate"),
        # a mock AWB does not exist on delhivery.com, so there is no page to link to
        "tracking_url": None if mock else f"https://www.delhivery.com/track-v2/package/{awb}",
    }


async def request_reattempt(awb: str) -> bool:
    """Ask the courier to try the delivery again. True if the courier took the request.
    VERIFY: Delhivery has an NDR action API, but we have not seen its exact request, so with a real
    token we return False and the caller hands the request to a human instead of guessing."""
    if not get_settings().use_mock_courier:
        return False
    if await mock_delhivery.stage_of(awb) is None:
        return False
    await mock_delhivery.set_stage(awb, "reattempt")
    return True
