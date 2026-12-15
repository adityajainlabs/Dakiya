import httpx

from .config import get_settings


async def track(awb: str) -> dict | None:
    """Return a small, agent-friendly summary of a Delhivery shipment."""
    s = get_settings()
    async with httpx.AsyncClient(base_url=s.delhivery_base_url, timeout=20) as c:
        r = await c.get(
            "/api/v1/packages/json/",
            params={"waybill": awb},
            headers={"Authorization": f"Token {s.delhivery_token}"},
        )
        r.raise_for_status()
        data = r.json().get("ShipmentData") or []
    if not data:
        return None
    sh = data[0].get("Shipment", {})
    st = sh.get("Status", {}) or {}
    scans = sh.get("Scans") or []
    last = (scans[-1].get("ScanDetail") if scans else {}) or {}
    return {
        "awb": awb,
        "status": st.get("Status"),            # e.g. In Transit, Dispatched, Delivered, Pending
        "status_type": st.get("StatusType"),   # e.g. UD, DL, RT
        "location": st.get("StatusLocation") or last.get("ScannedLocation"),
        "updated_at": st.get("StatusDateTime"),
        "instructions": st.get("Instructions"),
        "expected_delivery": sh.get("ExpectedDeliveryDate") or sh.get("PromisedDeliveryDate"),
        "tracking_url": f"https://www.delhivery.com/track-v2/package/{awb}",
    }
