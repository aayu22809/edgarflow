"""Insider-history features with explicit anti-leakage rules."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta


def _to_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def build_history_snapshot(trades: list[dict], as_of_ts) -> dict:
    as_of = _to_datetime(as_of_ts)
    stats = defaultdict(lambda: {"n_prior_buys_2y": 0, "n_prior_sells_2y": 0, "last_seen_ts": None})

    for trade in trades:
        trade_ts = _to_datetime(trade["as_of_ts"])
        if trade_ts >= as_of:
            continue
        if trade_ts < as_of - timedelta(days=730):
            continue
        insider = trade["insider_key"]
        stat = stats[insider]
        if trade.get("transaction_code") == "P":
            stat["n_prior_buys_2y"] += 1
        elif trade.get("transaction_code") == "S":
            stat["n_prior_sells_2y"] += 1
        if stat["last_seen_ts"] is None or trade_ts > stat["last_seen_ts"]:
            stat["last_seen_ts"] = trade_ts
    return dict(stats)


def attach_prior_outcomes(trades: list[dict], horizon_label: str) -> list[dict]:
    history = defaultdict(list)
    ordered = sorted(trades, key=lambda item: _to_datetime(item["as_of_ts"]))
    output = []
    for trade in ordered:
        insider = trade["insider_key"]
        prior = history[insider]
        wins = sum(1 for item in prior if item.get(horizon_label) == 1)
        total = len(prior)
        enriched = dict(trade)
        enriched["n_prior_trades"] = total
        enriched["prior_win_rate"] = wins / total if total else None
        output.append(enriched)
        history[insider].append(trade)
    return output


def cluster_summary(trades: list[dict], window_days: int = 5) -> dict:
    if not trades:
        return {"cluster_size_5d": 0, "cluster_value_5d": 0.0}

    ordered = sorted(trades, key=lambda item: _to_datetime(item["transaction_date"]))
    anchor = _to_datetime(ordered[-1]["transaction_date"])
    start = anchor - timedelta(days=window_days)
    unique_insiders = set()
    total_value = 0.0
    for trade in ordered:
        trade_ts = _to_datetime(trade["transaction_date"])
        if trade_ts >= start:
            unique_insiders.add(trade["insider_key"])
            total_value += float(trade.get("transaction_value") or 0.0)
    return {
        "cluster_size_5d": max(1, len(unique_insiders)),
        "cluster_value_5d": total_value,
    }
