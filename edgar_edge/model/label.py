"""Forward-return label helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta


@dataclass(frozen=True)
class ForwardLabel:
    ret: float
    spy_ret: float
    car: float
    label_pos: int
    label_big: int


def next_regular_session_open(filed_at: datetime) -> date:
    candidate = filed_at.date() + timedelta(days=1)
    if filed_at.time() >= time(16, 0):
        candidate += timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def compute_forward_label(entry_price: float, exit_price: float, spy_entry: float, spy_exit: float) -> ForwardLabel:
    ret = exit_price / entry_price - 1.0
    spy_ret = spy_exit / spy_entry - 1.0
    car = ret - spy_ret
    return ForwardLabel(
        ret=ret,
        spy_ret=spy_ret,
        car=car,
        label_pos=int(car > 0),
        label_big=int(car > 0.05),
    )
