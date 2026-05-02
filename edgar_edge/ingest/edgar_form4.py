"""Form 4 ingestion built on edgartools."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

from edgar_edge._deps import require
from edgar_edge.config import Settings
from edgar_edge.features.trade import classify_10b5_1_text, is_modeling_candidate


@dataclass
class Form4Transaction:
    accession_no: str
    filed_at: str
    transaction_date: str
    cik_issuer: str | None
    ticker: str | None
    cik_reporter: str | None
    reporter_name: str | None
    is_director: bool
    is_officer: bool
    officer_title: str | None
    is_ten_percent_owner: bool
    transaction_code: str | None
    shares: float | None
    price_per_share: float | None
    transaction_value: float | None
    acquired_disposed: str | None
    post_transaction_shares: float | None
    is_10b5_1: bool


def _safe_float(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_rows_from_filing(filing) -> Iterable[Form4Transaction]:
    form4 = filing.obj()
    if form4 is None:
        return []

    accession_no = getattr(filing, "accession_number", None) or getattr(filing, "accession_no", "")
    filed_at = str(getattr(filing, "filing_date", "") or getattr(filing, "filed_at", ""))
    ticker = getattr(getattr(form4, "issuer", None), "ticker", None)
    cik_issuer = str(getattr(getattr(form4, "issuer", None), "cik", "") or "") or None
    cik_reporter = str(getattr(form4, "reporting_owner_cik", "") or "") or None
    reporter_name = getattr(form4, "insider_name", None)
    position = getattr(form4, "position", None)
    footnotes = str(getattr(form4, "footnotes", "") or "")
    planned_flag = classify_10b5_1_text(footnotes)
    market_trades = getattr(form4, "market_trades", None)
    if market_trades is None or len(market_trades) == 0:
        return []

    rows: list[Form4Transaction] = []
    for _, tx in market_trades.iterrows():
        shares = _safe_float(tx.get("Shares"))
        price = _safe_float(tx.get("Price"))
        rows.append(
            Form4Transaction(
                accession_no=accession_no,
                filed_at=filed_at,
                transaction_date=str(tx.get("Date", "")),
                cik_issuer=cik_issuer,
                ticker=ticker,
                cik_reporter=cik_reporter,
                reporter_name=reporter_name,
                is_director="director" in str(position or "").lower(),
                is_officer=bool(position) and "director" not in str(position).lower(),
                officer_title=position,
                is_ten_percent_owner=False,
                transaction_code=tx.get("Code"),
                shares=shares,
                price_per_share=price,
                transaction_value=(shares * price) if shares is not None and price is not None else None,
                acquired_disposed=tx.get("AcquiredDisposed"),
                post_transaction_shares=_safe_float(tx.get("Remaining")),
                is_10b5_1=planned_flag,
            )
        )
    return rows


def fetch_form4_transactions(start: str, end: str, settings: Settings) -> list[dict]:
    edgar = require("edgar")
    edgar.set_identity(settings.sec_user_agent)
    filings = edgar.get_filings(form="4", filing_date=f"{start}:{end}")

    rows: list[dict] = []
    for filing in filings:
        for row in _extract_rows_from_filing(filing):
            rows.append(asdict(row))
    return rows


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

