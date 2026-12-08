from app.mapping import (
    alert_signature,
    build_chatter_body,
    build_lot_vals,
    compute_status,
    country_slug,
    decode_business_key,
    index_alerts,
    odoo_business_key,
    should_schedule_activity,
)
from tests.data import EMPTY_ALERTS, batch, expired, measurement_alerts, out_of_range

B = batch()


def test_business_key_unique_across_countries_and_decodable():
    assert odoo_business_key("brazil", 1) == "brazil:1" != odoo_business_key("ecuador", 1)
    assert decode_business_key("brazil:1") == ("brazil", 1)
    assert decode_business_key("bresil:LOT-BR-001") is None  # pre-migration key
    assert decode_business_key("") is None
    assert country_slug(" Brazil ") == "brazil"


def test_ok_batch_without_alert():
    idx = index_alerts(EMPTY_ALERTS)
    assert compute_status(B, idx) == "ok"
    assert build_chatter_body(B, idx) is None
    assert should_schedule_activity(B, idx) is False
    vals = build_lot_vals(B, "brazil", product_id=1, idx=idx)
    assert vals["name"] == vals["x_futurekawa_lot_id"] == "brazil:1"
    assert vals["x_futurekawa_pays"] == "brazil"
    assert vals["x_futurekawa_exploitation"] == "Fazenda X"
    assert vals["x_futurekawa_entrepot_id"] == "1"
    assert vals["x_futurekawa_date_stockage"] == "2026-05-19 00:00:00"
    assert "x_futurekawa_derniere_temperature" not in vals


def test_expired_batch():
    idx = index_alerts(expired(B))
    assert compute_status(B, idx) == "expired"
    assert "expired" in build_chatter_body(B, idx)
    assert should_schedule_activity(B, idx) is True


def test_low_reading_is_in_alert_without_activity():
    idx = index_alerts(measurement_alerts(out_of_range(1, "low")))
    assert compute_status(B, idx) == "in_alert"
    assert should_schedule_activity(B, idx) is False
    vals = build_lot_vals(B, "brazil", product_id=1, idx=idx)
    assert vals["x_futurekawa_derniere_temperature"] == 35.0
    assert vals["x_futurekawa_derniere_humidite"] == 50.0
    assert vals["x_futurekawa_derniere_mesure_le"] == "2026-07-06 14:32:05"


def test_critical_reading_schedules_activity_only_for_its_warehouse():
    assert should_schedule_activity(B, index_alerts(measurement_alerts(out_of_range(1, "critical")))) is True
    other = index_alerts(measurement_alerts(out_of_range(2, "critical")))
    assert compute_status(B, other) == "ok"
    assert should_schedule_activity(B, other) is False


def test_signature_combines_expiration_and_reading():
    alerts = expired(B)
    alerts["out_of_range_measurements"] = [out_of_range(1, "critical")]
    signature = alert_signature(B, index_alerts(alerts))
    assert "expired" in signature and "temperature too high" in signature
    assert alert_signature(B, index_alerts(EMPTY_ALERTS)) is None
