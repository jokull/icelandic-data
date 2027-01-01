"""Health probe for Flettu's authenticated company-financials API."""

from __future__ import annotations

import os

import pytest

BASE = "https://flettu.is/api/v1"
KENNITALA = "5402062010"  # Festi hf.


def _key() -> str:
    key = os.environ.get("FLETTU_API_KEY")
    if not key:
        pytest.skip("FLETTU_API_KEY is not configured")
    return key


def test_flettu_returns_sourced_revenue(http):
    response = http.get(
        f"{BASE}/companies/{KENNITALA}/figures",
        params=[("years", 2025), ("metrics", "revenue")],
        headers={"Authorization": f"Bearer {_key()}"},
    )
    assert response.status_code == 200, response.text[:500]
    payload = response.json()
    assert payload["kennitala"] == KENNITALA
    assert payload["name"] == "Festi hf."
    assert payload["status"] == "ready"
    assert payload["figures"], "Festi 2025 revenue unexpectedly missing"

    figure = payload["figures"][0]
    assert figure["metric"] == "revenue"
    assert figure["value"] > 0
    assert figure["scope"] in {"consolidated", "parent"}
    assert figure["source"]["page"] > 0
    assert figure["source"]["pdf_url"].startswith(f"{BASE}/documents/")
