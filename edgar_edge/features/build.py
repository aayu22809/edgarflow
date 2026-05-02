"""Modeling table assembly."""

from __future__ import annotations

from collections import defaultdict

from edgar_edge.features.insider import attach_prior_outcomes, build_history_snapshot, cluster_summary
from edgar_edge.features.market import (
    dist_from_52w_high,
    dist_from_52w_low,
    market_cap_bucket,
    realized_volatility,
    trailing_return,
)


def build_modeling_rows(
    trades: list[dict],
    price_history_by_ticker: dict[str, dict],
    market_caps: dict[str, float] | None = None,
) -> list[dict]:
    market_caps = market_caps or {}
    trades = attach_prior_outcomes(trades, "label_21_pos")
    ticker_groups = defaultdict(list)
    for trade in trades:
        ticker_groups[trade["ticker"]].append(trade)

    snapshot_by_ts = {
        trade["as_of_ts"]: build_history_snapshot(trades, trade["as_of_ts"])
        for trade in trades
    }

    rows = []
    for trade in trades:
        ticker = trade["ticker"]
        prices = price_history_by_ticker[ticker]
        closes = prices["close"]
        history = snapshot_by_ts[trade["as_of_ts"]].get(trade["insider_key"], {})
        cluster = cluster_summary(ticker_groups[ticker])
        row = dict(trade)
        row.update(
            {
                "dist_from_52w_high": dist_from_52w_high(closes),
                "dist_from_52w_low": dist_from_52w_low(closes),
                "ret_21d": trailing_return(closes, 21),
                "ret_63d": trailing_return(closes, 63),
                "ret_252d": trailing_return(closes, 252),
                "vol_21d": realized_volatility(closes, 21),
                "dollar_volume_20d_median": prices.get("dollar_volume_20d_median"),
                "market_cap_bucket": market_cap_bucket(market_caps.get(ticker)),
                "n_prior_buys_2y": history.get("n_prior_buys_2y", 0),
                "n_prior_sells_2y": history.get("n_prior_sells_2y", 0),
                "prior_win_rate": history.get("prior_win_rate"),
                "cluster_size_5d": cluster["cluster_size_5d"],
                "cluster_value_5d": cluster["cluster_value_5d"],
            }
        )
        rows.append(row)
    return rows
