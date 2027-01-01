"""Client for Flettu company data, financials, and annual-report PDFs.

Flettu exposes structured Icelandic company data through an authenticated HTTP
API. Set ``FLETTU_API_KEY`` or, on macOS, store the key in Keychain under the
service name ``flettu-api-key`` and account ``jokull``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

BASE_URL = "https://flettu.is/api/v1"
RAW_DIR = Path(__file__).parent.parent / "data" / "raw" / "flettu"
DEFAULT_METRICS = ["revenue", "net_profit", "total_assets", "total_equity"]
KT_PATTERN = re.compile(r"^\d{10}$")


def normalize_kennitala(value: str) -> str:
    """Return a validated 10-digit kennitala."""
    kennitala = re.sub(r"\D", "", value)
    if not KT_PATTERN.fullmatch(kennitala):
        raise ValueError("kennitala must contain exactly 10 digits")
    return kennitala


def resolve_api_key(explicit: str | None = None) -> str:
    """Resolve the API key without ever printing it."""
    if explicit:
        return explicit
    if value := os.environ.get("FLETTU_API_KEY"):
        return value
    if sys.platform == "darwin":
        result = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-a",
                os.environ.get("USER", "jokull"),
                "-s",
                "flettu-api-key",
                "-w",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise RuntimeError(
        "Flettu authentication is required. Set FLETTU_API_KEY or store a key "
        "in macOS Keychain as service 'flettu-api-key'."
    )


class FlettuClient:
    """Small synchronous client for the documented Flettu API."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = BASE_URL,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_key = resolve_api_key(api_key)
        self.http = httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
                "User-Agent": "icelandic-data/0.1 (+https://github.com/jokull/icelandic-data)",
            },
            follow_redirects=True,
            timeout=60.0,
            transport=transport,
        )

    def __enter__(self) -> FlettuClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.http.close()

    def _get(self, path: str, *, params: Any = None) -> httpx.Response:
        response = self.http.get(path, params=params)
        if response.status_code == 401:
            raise RuntimeError(
                "Flettu rejected the API key. Keys expire after 30 days; "
                "create a replacement at https://flettu.is/stjornbord/tengingar?app=api"
            )
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "later")
            raise RuntimeError(f"Flettu rate limit reached; retry {retry_after}")
        response.raise_for_status()
        return response

    def search(self, query: str, *, limit: int = 10) -> dict[str, Any]:
        return self._get("/directory", params={"q": query, "limit": limit}).json()

    def company(self, kennitala: str) -> dict[str, Any]:
        kt = normalize_kennitala(kennitala)
        return self._get(f"/directory/{kt}").json()

    def figures(
        self,
        kennitala: str,
        *,
        years: list[int] | None = None,
        metrics: list[str] | None = None,
    ) -> dict[str, Any]:
        kt = normalize_kennitala(kennitala)
        params: list[tuple[str, str | int]] = []
        for year in years or []:
            params.append(("years", year))
        for metric in metrics or DEFAULT_METRICS:
            params.append(("metrics", metric))
        return self._get(f"/companies/{kt}/figures", params=params).json()

    def financials(self, kennitala: str) -> dict[str, Any]:
        kt = normalize_kennitala(kennitala)
        return self._get(f"/companies/{kt}/financials").json()

    def download_report(
        self,
        kennitala: str,
        *,
        year: int,
        scope: str = "consolidated",
        output_dir: Path = RAW_DIR,
    ) -> Path:
        kt = normalize_kennitala(kennitala)
        company = self.company(kt)
        filings = [
            filing
            for filing in company.get("filings", [])
            if filing.get("year") == year and filing.get("document_id")
        ]
        if not filings:
            raise RuntimeError(f"No stored annual report for {kt} in {year}")

        priorities = [scope, "consolidated", "parent", "unknown"]
        chosen = min(
            filings,
            key=lambda item: priorities.index(item.get("scope"))
            if item.get("scope") in priorities
            else len(priorities),
        )
        response = self._get(f"/documents/{chosen['document_id']}/file")
        if not response.content.startswith(b"%PDF"):
            raise RuntimeError("Flettu document response was not a PDF")

        target = output_dir / kt / f"{year}.pdf"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.content)
        return target


@dataclass(frozen=True)
class CompanySummary:
    kennitala: str
    name: str
    status: str | None
    available_years: list[int]

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> CompanySummary:
        identity = payload.get("identity") or {}
        company_status = payload.get("company_status") or {}
        status_values = company_status.get("values") or []
        return cls(
            kennitala=identity.get("kennitala", ""),
            name=identity.get("name", ""),
            status=status_values[0] if status_values else None,
            available_years=payload.get("available_years")
            or (payload.get("report_availability") or {}).get("stored_years", []),
        )


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Query Flettu company data")
    subparsers = parser.add_subparsers(dest="command", required=True)

    search_parser = subparsers.add_parser("search", help="Search companies")
    search_parser.add_argument("query")
    search_parser.add_argument("--limit", type=int, default=10)

    info_parser = subparsers.add_parser("info", help="Show company summary")
    info_parser.add_argument("kennitala")
    info_parser.add_argument("--raw", action="store_true")

    figures_parser = subparsers.add_parser("figures", help="Show financial figures")
    figures_parser.add_argument("kennitala")
    figures_parser.add_argument("--year", type=int, action="append", dest="years")
    figures_parser.add_argument("--metric", action="append", dest="metrics")

    financials_parser = subparsers.add_parser(
        "financials", help="Show the full financial observation payload"
    )
    financials_parser.add_argument("kennitala")

    reports_parser = subparsers.add_parser("reports", help="List annual reports")
    reports_parser.add_argument("kennitala")

    download_parser = subparsers.add_parser("download", help="Download annual report PDF")
    download_parser.add_argument("kennitala")
    download_parser.add_argument("--year", type=int, required=True)
    download_parser.add_argument(
        "--scope", choices=["consolidated", "parent", "unknown"], default="consolidated"
    )
    download_parser.add_argument("--output-dir", type=Path, default=RAW_DIR)

    args = parser.parse_args()
    with FlettuClient() as client:
        if args.command == "search":
            _print_json(client.search(args.query, limit=args.limit))
        elif args.command == "info":
            payload = client.company(args.kennitala)
            _print_json(payload if args.raw else CompanySummary.from_payload(payload).__dict__)
        elif args.command == "figures":
            _print_json(
                client.figures(args.kennitala, years=args.years, metrics=args.metrics)
            )
        elif args.command == "financials":
            _print_json(client.financials(args.kennitala))
        elif args.command == "reports":
            payload = client.company(args.kennitala)
            _print_json(payload.get("filings", []))
        elif args.command == "download":
            path = client.download_report(
                args.kennitala,
                year=args.year,
                scope=args.scope,
                output_dir=args.output_dir,
            )
            print(path)


if __name__ == "__main__":
    main()
