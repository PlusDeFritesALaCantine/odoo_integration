"""Shared FutureKawa payloads (new normalized contract) for the sync tests."""
import httpx
import respx

BACKEND_URL = "http://backend-test:8002"
COUNTRY_IDS = {"brazil": 1, "ecuador": 2}
EMPTY_ALERTS = {"problematic_batches": [], "out_of_range_measurements": []}
FARMS = {1: [{"id": 1, "name": "Fazenda X", "country_id": 1},
             {"id": 3, "name": "Fazenda Corrigee", "country_id": 1}],
         2: [{"id": 2, "name": "Finca Y", "country_id": 2}]}


def batch(id_=1, warehouse_id=1, farm=(1, "Fazenda X"), storage="2026-05-19T00:00:00Z"):
    return {"id": id_, "storage_date": storage, "status": "ok", "warehouse_id": warehouse_id,
            "farm_id": farm[0], "warehouse": {"id": warehouse_id, "address": None, "country_id": 1},
            "farm": {"id": farm[0], "name": farm[1], "location": "Brazil", "country_id": 1}}


def expired(b):
    return {"problematic_batches": [{"batch": b, "reason": f"Batch #{b['id']} expired: stored 400 days ago"}],
            "out_of_range_measurements": []}


def out_of_range(warehouse_id, severity, temperature=35.0, humidity=50.0, reason="temperature too high"):
    return {"batch": None, "reason": reason, "severity": severity, "measurement": {
        "id": 10 + warehouse_id, "temperature": temperature, "humidity": humidity,
        "timestamp": "2026-07-06T14:32:05Z", "sensor_id": warehouse_id, "batch_id": None,
        "sensor": {"id": warehouse_id, "description": "s", "mqtt_topic": "t", "warehouse_id": warehouse_id}}}


def measurement_alerts(*items):
    return {"problematic_batches": [], "out_of_range_measurements": list(items)}


def mock_countries(slugs, batches_by, alerts_by=None, fail=()):
    """Mocks the backend for the given country slugs; slugs in `fail` are unreachable."""
    alerts_by = alerts_by or {}
    respx.get(f"{BACKEND_URL}/countries").mock(return_value=httpx.Response(
        200, json=[{"id": COUNTRY_IDS[s], "url": "x"} for s in slugs]))
    for s in slugs:
        cid = COUNTRY_IDS[s]
        base = f"{BACKEND_URL}/countries/{cid}"
        if s in fail:
            respx.route(url__startswith=base).mock(side_effect=httpx.ConnectError("offline"))
            continue
        respx.get(f"{base}/parameters").mock(return_value=httpx.Response(200, json={"id": cid, "name": s.title()}))
        respx.get(f"{base}/batches").mock(return_value=httpx.Response(200, json=batches_by.get(s, [])))
        respx.get(f"{base}/alerts").mock(return_value=httpx.Response(200, json=alerts_by.get(s, EMPTY_ALERTS)))
        respx.get(f"{base}/farms").mock(return_value=httpx.Response(200, json=FARMS.get(cid, [])))
