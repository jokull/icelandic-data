"""
Seðlabanki FX intervention — CBI net purchases/sales, FX market turnover,
FX reserves, and the ISK/EUR mid rate, monthly since 2009 (series start;
the 2017-03 capital-control liberalization is the intervention-float
regime anchor, so pre/post contrast needs the controls era included).

Sources (all public, no auth):
  1. XML time series (direct HTTP — NOT the fr.sedlabanki.is SDMX proxy):
     - GroupID 8 "Velta á gjaldeyrismarkaði" (FX market, DAILY since Jan 2009):
         * TS 282  Heildarvelta, M.eur          (market turnover)
         * TS 284  Heildarvelta, M.kr.          (market turnover)
         * TS 285  Gjaldeyrissala SÍ í ISK      (CBI *sales* of FX, M.kr.)
         * TS 287  Gjaldeyriskaup SÍ í ISK      (CBI *purchases* of FX, M.kr.)
     - TS 4064  Evra, skráð miðgengi (EUR mid rate, DAILY)
  2. CBI balance sheet Excel ("Sedlabanki" sheet, MONTHLY since 1994-01) —
     the "Gjaldeyrisforði (erlendar eignir, a-f)" memo line is FX reserves.
     Served from sedlabanki.is/library through the
     gagnabanki.sedlabanki.is/api/download
     proxy (same path the existing balance-sheets/newcredit fetches use).

The daily series are summed per calendar month. Reserves and the ISK/EUR mid
rate are month-end. `net_purchases_mkr` is positive when the CBI bought FX
(kaup) and negative when it sold (sala) — during COVID 2020-21 the CBI was a
net SELLER of FX (defending the króna), flipping to a net buyer from mid-2025.

Usage:
    uv run python scripts/sedlabanki_fx.py list        # show series found
    uv run python scripts/sedlabanki_fx.py fetch       # raw + processed CSV
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import date
from pathlib import Path

import httpx
import polars as pl
from openpyxl import load_workbook

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

XML_BASE = "https://sedlabanki.is/xmltimeseries/Default.aspx"
FX_GROUP = 8          # Velta á gjaldeyrismarkaði
EUR_MID_TS = 4064     # Evra, skráð miðgengi
CB_BALANCE_LIBRARY = (
    "https://sedlabanki.is/library?itemid=c0126d81-fd88-42bd-aee3-449e09b9089f"
)
PROXY = "https://gagnabanki.sedlabanki.is/api/download"
START_DATE = "2009-01-01"  # daily XML series start; covers controls era (2009-2017) + intervention-float (2017-03 onward) for a pre/post regime contrast

RAW_DIR = Path(__file__).parent.parent / "data" / "raw" / "sedlabanki"
PROCESSED_DIR = Path(__file__).parent.parent / "data" / "processed"

OUT_CSV = PROCESSED_DIR / "sedlabanki_fx_intervention.csv"

# group 8 series this pipeline depends on -> English label
FX_SERIES = {
    282: "FX market turnover, M.eur",
    284: "FX market turnover, M.kr",
    285: "CBI FX sales (gjaldeyrissala), M.kr",
    287: "CBI FX purchases (gjaldeyriskaup), M.kr",
}

# "Sedlabanki" sheet row numbers in the balance-sheet workbook (stable layout)
_CB_ROW_DATES = 9
# The reserves row is found by label, not number: CBI inserts balance-sheet lines
# above it (row 60 -> 61 in Nov 2026). Match the line itself, not the
# "Aðrar eignir í gjaldeyrisforða" asset line that also contains the word.
_CB_RESERVES_LABEL = "Gjaldeyrisforði/"


def reserves_row_index(ws) -> int:
    """1-based row of the 'Gjaldeyrisforði/ Foreign exchange reserves' memo line."""
    for i, (label,) in enumerate(ws.iter_rows(min_col=1, max_col=1, values_only=True), 1):
        if isinstance(label, str) and label.strip().startswith(_CB_RESERVES_LABEL):
            return i
    raise ValueError("CBI reserves row 'Gjaldeyrisforði/' not found in Sedlabanki sheet")


def _client() -> httpx.Client:
    return httpx.Client(timeout=60.0, follow_redirects=True, headers={"User-Agent": "icelandic-data/1.0"})


def fetch_fx_market(client: httpx.Client) -> Path:
    """Daily FX market turnover + CBI purchases/sales (GroupID 8) as raw CSV."""
    params = {"DagsFra": START_DATE, "GroupID": FX_GROUP, "Type": "csv"}
    r = client.get(XML_BASE, params=params)
    r.raise_for_status()
    out = RAW_DIR / "fx_market_daily.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    archive = RAW_DIR / "archive" / (hashlib.sha256(r.content).hexdigest() + out.suffix)
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(r.content)
    out.write_bytes(r.content)
    print(f"  {out.name}: {len(r.text.splitlines())} daily rows")
    return out


def fetch_eur_mid(client: httpx.Client) -> Path:
    """Daily EUR mid rate (TS 4064) as raw CSV."""
    params = {"DagsFra": START_DATE, "TimeSeriesID": EUR_MID_TS, "Type": "csv"}
    r = client.get(XML_BASE, params=params)
    r.raise_for_status()
    out = RAW_DIR / "eur_mid_daily.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    archive = RAW_DIR / "archive" / (hashlib.sha256(r.content).hexdigest() + out.suffix)
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(r.content)
    out.write_bytes(r.content)
    print(f"  {out.name}: {len(r.text.splitlines())} daily rows")
    return out


def fetch_cb_balance_sheet(client: httpx.Client) -> Path:
    """CBI balance sheet workbook (monthly reserves) via the gagnabanki proxy."""
    r = client.post(PROXY, json={"url": CB_BALANCE_LIBRARY})
    r.raise_for_status()
    out = RAW_DIR / "cb_balance_sheets.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    archive = RAW_DIR / "archive" / (hashlib.sha256(r.content).hexdigest() + out.suffix)
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(r.content)
    out.write_bytes(r.content)
    print(f"  {out.name}: {len(r.content)} bytes")
    return out


def read_fx_market(path: Path) -> pl.DataFrame:
    """Parse the semicolon CSV from xmltimeseries into a tidy long frame.

    Line format:
        group;group_name;series_id;;series_name;description;date;value
    """
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        parts = line.split(";")
        if len(parts) < 8:
            continue
        try:
            series_id = int(parts[2])
        except ValueError:
            continue
        if series_id not in FX_SERIES:
            continue
        try:
            value = float(parts[7])
        except ValueError:
            continue
        # dates look like "1/2/2019 12:00:00 AM"
        d = pl.Series([parts[6]]).str.to_date("%m/%d/%Y %I:%M:%S %p")[0]
        rows.append({"date": d, "series_id": series_id, "value_mkr": value})
    df = pl.DataFrame(rows, schema={
        "date": pl.Date,
        "series_id": pl.Int32,
        "value_mkr": pl.Float64,
    })
    if df.is_empty():
        raise RuntimeError(f"no known FX series in {path}")
    return df


def read_mid_rate(path: Path) -> pl.DataFrame:
    """Parse a single-series xmltimeseries CSV (any TimeSeriesID) into date/value rows."""
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        parts = line.split(";")
        if len(parts) < 8:
            continue
        try:
            value = float(parts[7])
        except ValueError:
            continue
        d = pl.Series([parts[6]]).str.to_date("%m/%d/%Y %I:%M:%S %p")[0]
        rows.append({"date": d, "mid_rate": value})
    df = pl.DataFrame(rows, schema={"date": pl.Date, "mid_rate": pl.Float64})
    if df.is_empty():
        raise RuntimeError(f"no time series data in {path}")
    return df


def read_reserves(path: Path) -> pl.DataFrame:
    """Month-end FX reserves (M.kr.) from the 'Sedlabanki' sheet."""
    wb = load_workbook(path, data_only=True)
    ws = wb["Sedlabanki"]
    dates = next(ws.iter_rows(min_row=_CB_ROW_DATES, max_row=_CB_ROW_DATES, values_only=True))
    r_idx = reserves_row_index(ws)
    reserve_row = next(ws.iter_rows(min_row=r_idx, max_row=r_idx, values_only=True))
    if "Gjaldeyrisforði" not in str(reserve_row[0]) or dates[0] != "M.kr.":
        raise ValueError("CBI reserve row or unit changed")
    rows = []
    # Dates and values occupy the SAME workbook column; never compress blanks.
    for d, v in zip(dates[1:], reserve_row[1:]):
        if d is None and v is None:
            continue
        if not isinstance(d, date):
            raise ValueError(f"Unexpected reserve date: {d!r}")
        if v is None:
            continue
        if not isinstance(v, (int, float)) or v < 0:
            raise ValueError(f"Unexpected reserve value: {v!r}")
        dt = d.date() if hasattr(d, "date") else d
        rows.append({"date": dt, "reserves_mkr": float(v)})
    wb.close()
    if not rows:
        raise ValueError("No reserve observations")
    return pl.DataFrame(rows, schema={"date": pl.Date, "reserves_mkr": pl.Float64})


def build_monthly(fx_path: Path, eur_path: Path, cb_path: Path) -> pl.DataFrame:
    """Aggregate the three sources into one monthly wide frame."""
    fx = read_fx_market(fx_path)
    eur = read_mid_rate(eur_path)
    res = read_reserves(cb_path)

    fx = fx.with_columns((pl.col("date").dt.truncate("1mo")).alias("month"))
    eur = eur.with_columns((pl.col("date").dt.truncate("1mo")).alias("month"))
    res = res.with_columns((pl.col("date").dt.truncate("1mo")).alias("month"))

    monthly = (
        fx.pivot(
            values="value_mkr",
            index="month",
            on="series_id",
            aggregate_function="sum",
        )
        .rename({str(k): v for k, v in {282: "turnover_meur", 284: "turnover_mkr", 285: "sales_mkr", 287: "purchases_mkr"}.items()})
    )
    required = {"turnover_meur", "turnover_mkr", "sales_mkr", "purchases_mkr"}
    if not required <= set(monthly.columns):
        raise ValueError("Missing FX market series; missing is not zero")
    # The official daily feed explicitly publishes zero-trading observations.
    # Preserve missing months as null rather than manufacturing inactivity.

    monthly = monthly.with_columns(
        (pl.col("purchases_mkr") - pl.col("sales_mkr")).alias("net_purchases_mkr")
    )

    # month-end EUR mid and month-end reserves
    eur_mid = (
        eur.sort("date")
        .group_by("month")
        .agg(pl.col("mid_rate").last().alias("isk_per_eur"))
    )
    reserves = (
        res.sort("date")
        .group_by("month")
        .agg(pl.col("reserves_mkr").last().alias("reserves_mkr"))
    )

    out = (
        monthly.join(eur_mid, on="month", how="left")
        .join(reserves, on="month", how="left")
        .sort("month")
        .with_columns([
            pl.col("month").alias("date"),
            pl.lit("CBI FX intervention: net purchases (kaup-sala), market turnover, reserves, ISK/EUR mid").alias("item_en"),
        ])
        .select([
            "date",
            "net_purchases_mkr",
            "purchases_mkr",
            "sales_mkr",
            "turnover_mkr",
            "reserves_mkr",
            "isk_per_eur",
            "item_en",
        ])
    )
    return out


# CBI publishes each month's reserves workbook as a new library item, so the
# link is read off the page at run time. The page is Blazor Server (content
# arrives over a websocket), so that lookup needs headless Chromium (Tier 2).
LIQUIDITY_PAGE = "https://cb.is/statistics/international-reserves/"


def resolve_liquidity_url() -> str:
    """Current 'International Reserves <Month YYYY>' library link on LIQUIDITY_PAGE."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:  # pragma: no cover
        raise SystemExit("liquidity needs Playwright + Chromium: uv run playwright install chromium") from e
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(LIQUIDITY_PAGE, wait_until="networkidle", timeout=90_000)
        links = page.eval_on_selector_all(
            "a[href*='library/?itemid=']", "els => els.map(a => [a.innerText, a.href])"
        )
        browser.close()
    hits = sorted({href for text, href in links if "reserves" in text.lower()})
    if len(hits) != 1:
        raise ValueError(f"Expected one reserves workbook link on {LIQUIDITY_PAGE}, found {links}")
    return hits[0]


def read_liquidity(path: Path) -> pl.DataFrame:
    """SDDS reserve assets and predetermined net drains; preserve source signs."""
    wb = load_workbook(path, read_only=True, data_only=True)
    assets, drains = wb["I"], wb["II"]
    if assets.cell(5,1).value != 'M.kr.' or drains.cell(5,1).value != 'M.kr.':
        raise ValueError('Reserve liquidity units changed')
    checks = [(assets,2,'Official reserve assets'),(drains,2,'Foreign currency loans'),(drains,22,'Aggregate short and long'),(drains,31,'Other')]
    for sheet,col,label in checks:
        if not str(sheet.cell(7,col).value).startswith(label):
            raise ValueError('Reserve liquidity columns changed')
    a = {r[0].date():r[1] for r in assets.iter_rows(min_row=8,values_only=True) if isinstance(r[0],date)}
    rows = []
    for r in drains.iter_rows(min_row=8,values_only=True):
        if not isinstance(r[0],date): continue
        dt=r[0].date();parts=[r[1],r[21],r[30]]
        if dt not in a or a[dt] is None or any(v is None for v in parts): continue
        # II.1 loans/securities/deposits + II.2 forwards/futures + II.3 other.
        # In source conventions, an outflow is negative. Export drains positive.
        rows.append({'date':dt,'reserve_assets_mkr':float(a[dt]),'net_drains_12m_mkr':-sum(parts)})
    wb.close()
    if not rows: raise ValueError('No reserve liquidity observations')
    return pl.DataFrame(rows).sort('date')

def cmd_liquidity():
    RAW_DIR.mkdir(parents=True,exist_ok=True);PROCESSED_DIR.mkdir(parents=True,exist_ok=True)
    with _client() as client:
        url=resolve_liquidity_url();print(f'Reserve liquidity workbook: {url}')
        r=client.get(url);r.raise_for_status()
    path=RAW_DIR/'reserve_liquidity.xlsx';path.write_bytes(r.content)
    archive=RAW_DIR/'archive'/(hashlib.sha256(r.content).hexdigest()+'.xlsx')
    archive.parent.mkdir(parents=True,exist_ok=True);archive.write_bytes(r.content)
    df=read_liquidity(path)
    if (date.today()-df['date'].max()).days>75:
        raise ValueError(f'Reserve liquidity workbook stale: newest observation {df["date"].max()} from {url}')
    out=PROCESSED_DIR/'sedlabanki_reserve_liquidity.csv';df.write_csv(out)
    print(f'Wrote {len(df)} reserve liquidity rows to {out}')

def cmd_list() -> None:
    with _client() as client:
        path = fetch_fx_market(client)
    df = read_fx_market(path)
    print("\nDaily FX series available (monthly sums used downstream):")
    for row in (
        df.group_by("series_id")
        .agg([pl.col("value_mkr").count().alias("days"), pl.col("date").min().alias("from"), pl.col("date").max().alias("to")])
        .sort("series_id")
        .iter_rows()
    ):
        print(f"  TS {row[0]:<4} {FX_SERIES[row[0]]:<45} {row[1]} days  {row[2]} .. {row[3]}")


def cmd_fetch() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    print("Fetching Seðlabanki FX data...")
    with _client() as client:
        fx_path = fetch_fx_market(client)
        eur_path = fetch_eur_mid(client)
        cb_path = fetch_cb_balance_sheet(client)

    df = build_monthly(fx_path, eur_path, cb_path)
    df.write_csv(OUT_CSV)
    print(f"\nWrote {len(df)} monthly rows to {OUT_CSV}")
    print("\nCOVID era (2020-01 .. 2021-12):")
    covid = df.filter((pl.col("date") >= date(2020, 1, 1)) & (pl.col("date") <= date(2021, 12, 31)))
    with pl.Config(tbl_rows=30, tbl_width_chars=110):
        print(covid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list the daily FX series found upstream")
    sub.add_parser("fetch", help="fetch raw + write data/processed/sedlabanki_fx_intervention.csv")
    sub.add_parser("liquidity", help="fetch monthly reserve assets and scheduled 12-month net FX drains")
    args = parser.parse_args()
    if args.cmd == "liquidity":
        cmd_liquidity()
    elif args.cmd == "list":
        cmd_list()
    else:
        cmd_fetch()


if __name__ == "__main__":
    main()
