"""Walk-forward split logic."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class WalkForwardFold:
    train_start: datetime
    train_end: datetime
    calibration_end: datetime
    test_end: datetime


def _add_months(value: datetime, months: int) -> datetime:
    year = value.year + (value.month - 1 + months) // 12
    month = (value.month - 1 + months) % 12 + 1
    day = min(value.day, 28)
    return value.replace(year=year, month=month, day=day)


def generate_walk_forward_folds(
    start: datetime,
    end: datetime,
    train_months: int = 36,
    calibration_months: int = 3,
    test_months: int = 3,
    step_months: int = 3,
) -> list[WalkForwardFold]:
    folds = []
    cursor = start
    while True:
        train_end = _add_months(cursor, train_months)
        calibration_end = _add_months(train_end, calibration_months)
        test_end = _add_months(calibration_end, test_months)
        if test_end > end:
            break
        folds.append(
            WalkForwardFold(
                train_start=cursor,
                train_end=train_end,
                calibration_end=calibration_end,
                test_end=test_end,
            )
        )
        cursor = _add_months(cursor, step_months)
    return folds


def validate_fold_temporal_order(rows: list[dict], fold: WalkForwardFold) -> bool:
    train_ts = [row["as_of_ts"] for row in rows if fold.train_start <= row["as_of_dt"] < fold.train_end]
    test_ts = [row["as_of_ts"] for row in rows if fold.calibration_end <= row["as_of_dt"] < fold.test_end]
    if not train_ts or not test_ts:
        return True
    return max(train_ts) < min(test_ts)
