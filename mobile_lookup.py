"""Browser-independent mobile material lookup shared by HTTP routes and tests."""
from __future__ import annotations

import logging
from typing import Any

from db import WarehouseDB, normalize_sku, sum_quantities


def lookup_material_payload(
    database: WarehouseDB, raw_sku: str, logger: logging.Logger | None = None
) -> dict[str, Any]:
    """Resolve a scanned SKU and return material, balance, and location hints.

    The lookup always queries secondary tables with the canonical SKU stored in
    SQLite. This prevents an iOS-decoded variant from looking like a new item.
    """
    scanned_sku = normalize_sku(raw_sku)
    if not scanned_sku:
        return {"found": False, "sku": "", "description": "", "specification": "", "locations": [], "total": 0}

    material = database.get_material(scanned_sku)
    if not material:
        if logger:
            logger.info(
                "Mobile SKU lookup miss: raw=%r normalized=%r database=%s",
                raw_sku, scanned_sku, database.db_path,
            )
        return {"found": False, "sku": scanned_sku, "description": "", "specification": "", "locations": [], "total": 0}

    actual_sku = material["sku"]
    locations = []
    for location in database.list_locations(actual_sku, only_positive=True):
        quantity = database.get_balance(actual_sku, location)
        locations.append({"location": location, "quantity": quantity})

    history = database.list_movements(sku=actual_sku, limit=100)
    # The balance row is the authoritative current location, including at zero stock.
    preferred = database.get_preferred_location(actual_sku)
    if not preferred:
        preferred = next((
            m["location"] for m in history
            if m.get("movement_type") in ("入库", "库位调整")
        ), None)
    if not preferred:
        preferred = next((m["location"] for m in history if float(m.get("balance_after", 0)) > 0), None)
    if not preferred:
        preferred = next((item["location"] for item in locations if item["quantity"] > 0), None)

    return {
        "found": True,
        "sku": actual_sku,
        "description": material["description"],
        "specification": material.get("specification", ""),
        "locations": locations,
        "total": sum_quantities(item["quantity"] for item in locations),
        "preferred_location": preferred or "",
        "location_history": list(dict.fromkeys(m["location"] for m in history if m.get("location"))),
    }
