"""Market-context features."""

from __future__ import annotations

import math


def dist_from_52w_high(closes: list[float]) -> float:
    if not closes:
        return float("nan")
    current = closes[-1]
    trailing_high = max(closes[-252:] or closes)
    return current / trailing_high - 1.0


def dist_from_52w_low(closes: list[float]) -> float:
    if not closes:
        return float("nan")
    current = closes[-1]
    trailing_low = min(closes[-252:] or closes)
    return current / trailing_low - 1.0


def trailing_return(closes: list[float], lookback: int) -> float:
    if len(closes) <= lookback:
        return float("nan")
    return closes[-1] / closes[-1 - lookback] - 1.0


def realized_volatility(closes: list[float], lookback: int = 21) -> float:
    if len(closes) <= lookback:
        return float("nan")
    returns = []
    sample = closes[-(lookback + 1) :]
    for idx in range(1, len(sample)):
        prev_close = sample[idx - 1]
        close = sample[idx]
        if prev_close <= 0 or close <= 0:
            continue
        returns.append(math.log(close / prev_close))
    if len(returns) < 2:
        return float("nan")
    mean = sum(returns) / len(returns)
    variance = sum((item - mean) ** 2 for item in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(252.0)


def market_cap_bucket(market_cap: float | None) -> str | None:
    if market_cap is None:
        return None
    if market_cap < 500_000_000:
        return "micro"
    if market_cap < 2_000_000_000:
        return "small"
    if market_cap < 10_000_000_000:
        return "mid"
    return "large"
