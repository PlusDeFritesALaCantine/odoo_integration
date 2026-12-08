from __future__ import annotations

import httpx


class FuturekawaClient:
    """Synchronous HTTP client to backend_futurekawa (countries identified by id).

    HTTP errors are left to propagate: sync.py needs them to tell an unavailable
    country from a mapping error.
    """

    def __init__(self, base_url: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, json: dict | None = None) -> object:
        with httpx.Client(timeout=self.timeout) as client:
            response = client.request(method, f"{self.base_url}{path}", json=json)
            response.raise_for_status()
            return response.json()

    def fetch_countries(self) -> list[dict]:
        return self._request("GET", "/countries")

    def fetch_country(self, country_id: int) -> dict:
        return self._request("GET", f"/countries/{country_id}/parameters")

    def fetch_batches(self, country_id: int) -> list[dict]:
        return self._request("GET", f"/countries/{country_id}/batches")

    def fetch_alerts(self, country_id: int) -> dict:
        return self._request("GET", f"/countries/{country_id}/alerts")

    def fetch_farms(self, country_id: int) -> list[dict]:
        return self._request("GET", f"/countries/{country_id}/farms")

    def patch_batch(self, country_id: int, batch_id: int, fields: dict) -> dict:
        """PATCH, not PUT: the API merges the supplied fields (exclude_unset)."""
        return self._request("PATCH", f"/countries/{country_id}/batches/{batch_id}", json=fields)
