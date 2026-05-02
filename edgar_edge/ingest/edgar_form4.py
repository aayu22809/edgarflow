"""Form 4 ingestion: discovery helpers, filtering, bulk XML pipeline entrypoints."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.config import Settings
from edgar_edge.features.trade import is_modeling_candidate
from edgar_edge.ingest.bulk_ingest import IngestOptions, run_bulk_form4_ingest
from edgar_edge.ingest.schema import Form4Transaction
from edgar_edge.ingest.windows import ingest_windows

def _monthly_windows(start: str, end: str):
    return ingest_windows(start, end, "monthly")

__all__ = [
    "Form4Transaction",
    "fetch_form4_transactions_with_summary",
    "filter_modeling_rows",
    "persist_raw_transactions",
    "ingest_windows",
    "_monthly_windows",
]


def fetch_form4_transactions_with_summary(
    start: str,
    end: str,
    settings: Settings,
    ingest_options: IngestOptions | None = None,
) -> tuple[list[dict], dict]:
    """Bulk concurrent ingest with manifest + caching; returns rows and summary."""
    opts = ingest_options or IngestOptions()
    rows, summary = run_bulk_form4_ingest(start, end, settings, opts)
    return rows, summary


def persist_raw_transactions(rows: list[dict], settings: Settings) -> Path | None:
    if not rows:
        return None

    pd = require("pandas")
    require("pyarrow")
    settings.ensure_dirs()
    frame = pd.DataFrame(rows)
    first_filed = datetime.fromisoformat(str(frame.iloc[0]["filed_at"]).split(" ")[0])
    out_dir = (
        settings.data_dir
        / "raw"
        / "form4"
        / f"year={first_filed:%Y}"
        / f"month={first_filed:%m}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"part-{datetime.utcnow():%Y%m%d%H%M%S}.parquet"
    frame.to_parquet(out_path, index=False)
    return out_path


def filter_modeling_rows(rows: list[dict], settings: Settings) -> list[dict]:
    return [row for row in rows if is_modeling_candidate(row, settings.min_transaction_value)]
