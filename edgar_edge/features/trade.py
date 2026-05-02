"""Transaction-level feature helpers."""

from __future__ import annotations


def classify_10b5_1_text(text: str | None) -> bool:
    if not text:
        return False
    normalized = str(text).lower().replace("-", "").replace(" ", "")
    return "10b51" in normalized


def transaction_value(row: dict) -> float:
    shares = float(row.get("shares") or 0.0)
    price = float(row.get("price_per_share") or 0.0)
    return shares * price


def is_modeling_candidate(row: dict, min_transaction_value: float) -> bool:
    value = row.get("transaction_value")
    if value is None:
        value = transaction_value(row)
    return (
        row.get("transaction_code") == "P"
        and row.get("acquired_disposed") == "A"
        and not bool(row.get("is_10b5_1"))
        and float(value or 0.0) >= min_transaction_value
    )
