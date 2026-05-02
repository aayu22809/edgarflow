"""Time-window helpers for filing discovery."""

from __future__ import annotations

from datetime import date, datetime, timedelta


def _parse_date(value: str) -> date:
    return datetime.fromisoformat(value).date()


def _month_end(value: date) -> date:
    if value.month == 12:
        return date(value.year + 1, 1, 1) - timedelta(days=1)
    return date(value.year, value.month + 1, 1) - timedelta(days=1)


def _quarter_end(value: date) -> date:
    q = (value.month - 1) // 3
    last_month = [3, 6, 9, 12][q]
    year = value.year
    last_day = {3: 31, 6: 30, 9: 30, 12: 31}[last_month]
    return date(year, last_month, last_day)


def monthly_windows(start: str, end: str) -> list[tuple[str, str]]:
    windows: list[tuple[str, str]] = []
    current = _parse_date(start)
    stop = _parse_date(end)
    while current <= stop:
        window_end = min(_month_end(current), stop)
        windows.append((current.isoformat(), window_end.isoformat()))
        current = window_end + timedelta(days=1)
    return windows


def quarterly_windows(start: str, end: str) -> list[tuple[str, str]]:
    windows: list[tuple[str, str]] = []
    current = _parse_date(start)
    stop = _parse_date(end)
    while current <= stop:
        boundary = _quarter_end(current)
        window_end = min(boundary, stop)
        windows.append((current.isoformat(), window_end.isoformat()))
        current = window_end + timedelta(days=1)
    return windows


def ingest_windows(start: str, end: str, mode: str) -> list[tuple[str, str]]:
    if mode == "monthly":
        return monthly_windows(start, end)
    if mode == "quarterly":
        return quarterly_windows(start, end)
    raise ValueError(f"Unsupported window mode: {mode}")
