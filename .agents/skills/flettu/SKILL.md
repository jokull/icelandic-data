---
name: flettu
description: Flettu API for Icelandic company lookup, financial figures, source pages, filings, and annual-report PDFs.
---

# Flettu

**Requires:** Tier 4 (restricted) — a free Flettu account and a 30-day API key.

Flettu is the primary structured source for Icelandic company financials in
this repository. It exposes figures read from annual reports, their scope,
verification status, source document, and page number. Use Skatturinn only as
an original-document fallback when Flettu does not hold a report.

## Authentication

Create a key at <https://flettu.is/stjornbord/tengingar?app=api> and set:

```bash
export FLETTU_API_KEY="fl_key_..."
```

Keys expire after 30 days. On Jolly's macOS host the key is stored in Keychain
as service `flettu-api-key`, account `jokull`; `scripts/flettu.py` reads that
entry automatically when the environment variable is absent.

## Commands

```bash
# Company summary and available report years
uv run python scripts/flettu.py info 540206-2010

# Core figures with source document and page
uv run python scripts/flettu.py figures 5402062010 --year 2025

# Select metrics or years (repeat flags)
uv run python scripts/flettu.py figures 5402062010 \
  --year 2025 --year 2024 \
  --metric revenue --metric net_profit

# List filings and their scope
uv run python scripts/flettu.py reports 5402062010

# Download the original PDF; consolidated is preferred by default
uv run python scripts/flettu.py download 5402062010 --year 2025

# Full research payload (large)
uv run python scripts/flettu.py financials 5402062010
```

## API contracts

Base URL: `https://flettu.is/api/v1`

| Endpoint | Purpose |
|---|---|
| `/directory?q=…` | Search published companies |
| `/directory/{kennitala}` | Company, filings, owners/governance, report coverage |
| `/companies/{kennitala}/figures` | Compact figures with evidence |
| `/companies/{kennitala}/financials` | Full observations, conflicts, warnings |
| `/documents/{document_id}/file` | Original annual-report PDF |

Send `Authorization: Bearer $FLETTU_API_KEY`. Repeat `years` and `metrics`
query parameters instead of comma-joining them.

## Interpretation rules

- Missing is never zero.
- Preserve `scope` (`consolidated`, `parent`, or `unknown`).
- Preserve currency, unit, fiscal period, and verification level.
- A filing catalogue proves that a report exists, not that every figure was
  extracted.
- Prefer the latest filing's current-year observation over an older filing's
  comparative value; inspect reported conflicts rather than summing versions.
- Cite the returned Flettu company page and the source PDF page for published
  analysis.

## Failure handling

- `401`: rotate the 30-day key.
- `429`: respect `Retry-After`; do not retry in a tight loop.
- A `ready` response with an empty `figures` array means the requested metric,
  year, or scope is not available; it is not a zero value.
- Keep the PDF extraction pipeline for notes or metrics Flettu has not yet
  structured.
