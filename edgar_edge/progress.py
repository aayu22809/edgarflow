"""Lightweight progress helpers for long-running CLI tasks."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Iterable

from edgar_edge._deps import require


def progress_step(message: str) -> None:
    print(f"[edge] {message}", flush=True)


def progress_iter(iterable: Iterable, description: str, total: int | None = None):
    tqdm = require("tqdm").tqdm
    return tqdm(iterable, desc=description, total=total, dynamic_ncols=True)


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


@contextmanager
def live_status(message: str, interval_seconds: float = 10.0):
    stop_event = threading.Event()
    started_at = time.time()

    def _worker():
        while not stop_event.wait(interval_seconds):
            elapsed = format_duration(time.time() - started_at)
            progress_step(f"{message} ... still running ({elapsed} elapsed)")

    progress_step(message)
    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop_event.set()
        thread.join(timeout=0.2)
