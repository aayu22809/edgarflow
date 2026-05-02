"""Shared Form 4 row schema for ingest and features."""

from __future__ import annotations

from dataclasses import dataclass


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
