import json
from pathlib import Path

import httpx
import pytest

from scripts import flettu


def json_response(payload, status=200):
    return httpx.Response(
        status,
        headers={"content-type": "application/json"},
        content=json.dumps(payload).encode(),
    )


def test_normalize_kennitala():
    assert flettu.normalize_kennitala("540206-2010") == "5402062010"
    with pytest.raises(ValueError, match="10 digits"):
        flettu.normalize_kennitala("123")


def test_figures_repeats_year_and_metric_query_params():
    def handler(request: httpx.Request):
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.url.params.get_list("years") == ["2025", "2024"]
        assert request.url.params.get_list("metrics") == ["revenue", "net_profit"]
        return json_response({"figures": []})

    client = flettu.FlettuClient(
        "test-key", transport=httpx.MockTransport(handler)
    )
    result = client.figures(
        "5402062010", years=[2025, 2024], metrics=["revenue", "net_profit"]
    )
    assert result == {"figures": []}


def test_download_prefers_consolidated_pdf(tmp_path: Path):
    def handler(request: httpx.Request):
        if request.url.path.endswith("/directory/5402062010"):
            return json_response(
                {
                    "filings": [
                        {
                            "year": 2025,
                            "scope": "parent",
                            "document_id": "parent-id",
                        },
                        {
                            "year": 2025,
                            "scope": "consolidated",
                            "document_id": "group-id",
                        },
                    ]
                }
            )
        assert request.url.path.endswith("/documents/group-id/file")
        return httpx.Response(200, content=b"%PDF-1.7\nexample")

    client = flettu.FlettuClient(
        "test-key", transport=httpx.MockTransport(handler)
    )
    path = client.download_report("5402062010", year=2025, output_dir=tmp_path)
    assert path == tmp_path / "5402062010" / "2025.pdf"
    assert path.read_bytes().startswith(b"%PDF")


def test_expired_key_has_actionable_error():
    client = flettu.FlettuClient(
        "expired",
        transport=httpx.MockTransport(lambda request: json_response({}, status=401)),
    )
    with pytest.raises(RuntimeError, match="expire after 30 days"):
        client.company("5402062010")


def test_company_summary_uses_report_availability():
    summary = flettu.CompanySummary.from_payload(
        {
            "identity": {"kennitala": "5402062010", "name": "Festi hf."},
            "company_status": {"values": ["ACTIVE"]},
            "report_availability": {"stored_years": [2025, 2024]},
        }
    )
    assert summary.name == "Festi hf."
    assert summary.status == "ACTIVE"
    assert summary.available_years == [2025, 2024]
