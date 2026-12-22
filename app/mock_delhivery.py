"""A pretend Delhivery for the demo. It answers in the same JSON shape as Delhivery's tracking API,
so app/delhivery.py reads both with the same code.

Shipments live in the SHOP's database (collection `mock_shipments`), not in Dakiya's: a courier is
part of the outside world. The demo panel (/demo-panel) moves a parcel from one stage to the next.
"""
import secrets
from datetime import timedelta

from .db import store_db
from .utils import now

# stage -> what Delhivery would report. VERIFY the exact wording against a real Delhivery account.
STAGES: dict[str, dict] = {
    "in_transit": {"Status": "In Transit", "StatusType": "UD", "Instructions": "Shipment picked up",
                   "StatusLocation": "Jaipur_Hub (Rajasthan)"},
    "out_for_delivery": {"Status": "Dispatched", "StatusType": "UD", "Instructions": "Out for delivery",
                         "StatusLocation": "Delhi_Dwarka (Delhi)"},
    "delivery_failed": {"Status": "Pending", "StatusType": "UD",
                        "Instructions": "Delivery attempt failed: consignee unavailable",
                        "StatusLocation": "Delhi_Dwarka (Delhi)"},
    "delivered": {"Status": "Delivered", "StatusType": "DL", "Instructions": "Delivered to consignee",
                  "StatusLocation": "Delhi_Dwarka (Delhi)"},
    "reattempt": {"Status": "In Transit", "StatusType": "UD", "Instructions": "Re-attempt scheduled",
                  "StatusLocation": "Delhi_Dwarka (Delhi)"},
    "returning": {"Status": "In Transit", "StatusType": "RT", "Instructions": "Returning to origin (RTO)",
                  "StatusLocation": "Delhi_Dwarka (Delhi)"},
}


def new_awb() -> str:
    return "DKY" + "".join(secrets.choice("0123456789") for _ in range(10))


async def set_stage(awb: str, stage: str) -> None:
    """Create the shipment if needed and add one scan. Raises KeyError for an unknown stage."""
    STAGES[stage]
    at = now()
    await store_db().mock_shipments.update_one(
        {"awb": awb},
        {"$set": {"stage": stage, "updated_at": at},
         "$push": {"scans": {"stage": stage, "at": at}},
         "$setOnInsert": {"expected": at + timedelta(days=3)}},
        upsert=True,
    )


async def stage_of(awb: str) -> str | None:
    doc = await store_db().mock_shipments.find_one({"awb": awb})
    return doc["stage"] if doc else None


async def raw(awb: str) -> dict:
    """The body Delhivery's GET /api/v1/packages/json/?waybill=... would return."""
    doc = await store_db().mock_shipments.find_one({"awb": awb})
    if not doc:
        return {"ShipmentData": []}
    scans = [{"ScanDetail": {
        "Scan": STAGES[s["stage"]]["Status"], "ScanDateTime": s["at"].isoformat(),
        "ScannedLocation": STAGES[s["stage"]]["StatusLocation"], "Instructions": STAGES[s["stage"]]["Instructions"],
    }} for s in doc["scans"]]
    return {"ShipmentData": [{"Shipment": {
        "AWB": awb,
        "Status": {**STAGES[doc["stage"]], "StatusDateTime": doc["updated_at"].isoformat()},
        "Scans": scans,
        "ExpectedDeliveryDate": doc["expected"].isoformat(),
    }}]}
