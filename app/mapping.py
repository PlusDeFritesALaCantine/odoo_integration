"""Pure transformation of FutureKawa data (batches + alerts) into Odoo values.

No I/O here (HTTP, XML-RPC): fully testable without mocks.

The Odoo custom fields keep their historical (French) technical names
(x_futurekawa_pays, x_futurekawa_exploitation…): renaming fields of a live Odoo
would drop their data. Only the values follow the English FutureKawa model.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


def odoo_business_key(country_id: int, batch_id: int) -> str:
    """Unique key across countries, used as stock.lot name + x_futurekawa_lot_id.

    Built from ids only, so renaming a country never changes it. stock.lot
    enforces unique(product_id, company_id, name) and every batch shares the
    same "green coffee" product: the country prefix keeps two countries' batch
    #1 apart when each country has its own API/database.
    """
    return f"{country_id}:{batch_id}"


def decode_business_key(key: str) -> tuple[int, int] | None:
    """'1:7' -> (1, 7). None if the key is not usable."""
    country, sep, batch = (key or "").partition(":")
    if not sep or not country.isdigit() or not batch.isdigit():
        return None
    return int(country), int(batch)


@dataclass
class AlertIndex:
    """Active alerts of one country, built once per sync cycle."""
    expired_batch_ids: dict[int, str] = field(default_factory=dict)
    """batch id -> reason."""
    warehouse_alerts: dict[int, tuple[str, str, dict]] = field(default_factory=dict)
    """warehouse id -> (reason, severity, measurement dict)."""


def index_alerts(alerts: dict) -> AlertIndex:
    """Builds an AlertIndex from the country API's GET /alerts response."""
    idx = AlertIndex()
    for item in alerts.get("problematic_batches", []):
        idx.expired_batch_ids[item["batch"]["id"]] = item["reason"]
    for item in alerts.get("out_of_range_measurements", []):
        measurement = item["measurement"]
        warehouse_id = (measurement.get("sensor") or {}).get("warehouse_id")
        if warehouse_id is not None:
            idx.warehouse_alerts[warehouse_id] = (item["reason"], item["severity"], measurement)
    return idx


def compute_status(batch: dict, idx: AlertIndex) -> str:
    """The API only knows ok/expired; "in_alert" is derived from the active
    alerts on the batch's warehouse."""
    if batch["id"] in idx.expired_batch_ids:
        return "expired"
    if batch.get("warehouse_id") in idx.warehouse_alerts:
        return "in_alert"
    return "ok"


def to_odoo_datetime(iso_timestamp: str) -> str:
    """Odoo XML-RPC expects "YYYY-MM-DD HH:MM:SS" in naive UTC."""
    dt = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def build_lot_vals(batch: dict, country_id: int, country_name: str, product_id: int, idx: AlertIndex) -> dict:
    """stock.lot values to create/write for this batch. Last temperature/humidity
    are only filled when the warehouse has an active out-of-range reading."""
    key = odoo_business_key(country_id, batch["id"])
    vals = {
        "name": key,
        "product_id": product_id,
        "x_futurekawa_lot_id": key,
        "x_futurekawa_pays": country_name,  # display only, never used to match
        "x_futurekawa_exploitation": (batch.get("farm") or {}).get("name") or "",
        "x_futurekawa_entrepot_id": str(batch.get("warehouse_id") or ""),
        "x_futurekawa_date_stockage": to_odoo_datetime(batch["storage_date"]),
        "x_futurekawa_statut": compute_status(batch, idx),
        "x_futurekawa_derniere_sync_le": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }
    alert = idx.warehouse_alerts.get(batch.get("warehouse_id"))
    if alert:
        measurement = alert[2]
        vals["x_futurekawa_derniere_temperature"] = measurement["temperature"]
        vals["x_futurekawa_derniere_humidite"] = measurement["humidity"]
        vals["x_futurekawa_derniere_mesure_le"] = to_odoo_datetime(measurement["timestamp"])
    return vals


def alert_signature(batch: dict, idx: AlertIndex) -> str | None:
    """Text of the active alert on this batch, or None. sync.py compares it to the
    last one posted so the same note is not reposted every cycle."""
    reasons = []
    if batch["id"] in idx.expired_batch_ids:
        reasons.append(idx.expired_batch_ids[batch["id"]])
    alert = idx.warehouse_alerts.get(batch.get("warehouse_id"))
    if alert:
        reasons.append(alert[0])
    return " / ".join(reasons) if reasons else None


def build_chatter_body(batch: dict, idx: AlertIndex) -> str | None:
    signature = alert_signature(batch, idx)
    return None if signature is None else f"FutureKawa alert: {signature}"


def should_schedule_activity(batch: dict, idx: AlertIndex) -> bool:
    """An activity only for the most severe cases: expired batch or a "critical"
    reading. A "low" reading stays a chatter note."""
    if batch["id"] in idx.expired_batch_ids:
        return True
    alert = idx.warehouse_alerts.get(batch.get("warehouse_id"))
    return bool(alert and alert[1] == "critical")


# --- Downstream: Odoo -> FutureKawa ---------------------------------------
#
# A correction made in Odoo (wrong farm, batch moved to another warehouse) is
# sent back to FutureKawa. Status, readings and identifiers are not: they are
# derived or would break the link between the two systems.

# Our own write bumps write_date: without a margin every pushed lot would look
# edited in Odoo straight away.
WRITE_TOLERANCE_SECONDS = 5


def _parse_odoo_datetime(value) -> datetime | None:
    """Odoo returns 'YYYY-MM-DD HH:MM:SS' naive UTC, or False when empty."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def edited_in_odoo(record: dict, tolerance_seconds: int = WRITE_TOLERANCE_SECONDS) -> bool:
    """True if the record was touched after our last write: from then on, Odoo
    wins for the fields sent back."""
    write_date = _parse_odoo_datetime(record.get("write_date"))
    if write_date is None:
        return False
    last_sync = _parse_odoo_datetime(record.get("x_futurekawa_derniere_sync_le"))
    if last_sync is None:
        return True  # never written by us
    return write_date > last_sync + timedelta(seconds=tolerance_seconds)


def fields_to_send_back(record: dict, batch: dict, farms_by_name: dict[str, int]) -> dict:
    """PATCH body for FutureKawa (API field names), {} if nothing differs.

    The farm is edited by name in Odoo but referenced by id in FutureKawa: an
    unknown farm name is ignored rather than created. An emptied Odoo field is
    never propagated as a deletion.
    """
    diff = {}
    farm_name = record.get("x_futurekawa_exploitation")
    current_farm = (batch.get("farm") or {}).get("name")
    if farm_name and farm_name != current_farm and farm_name in farms_by_name:
        diff["farm_id"] = farms_by_name[farm_name]

    warehouse = str(record.get("x_futurekawa_entrepot_id") or "").strip()
    if warehouse.isdigit() and int(warehouse) != batch.get("warehouse_id"):
        diff["warehouse_id"] = int(warehouse)

    storage = _parse_odoo_datetime(record.get("x_futurekawa_date_stockage"))
    if storage is not None:
        current = datetime.fromisoformat(batch["storage_date"].replace("Z", "+00:00"))
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        if abs((storage - current).total_seconds()) >= 1:
            diff["storage_date"] = storage.isoformat()
    return diff
