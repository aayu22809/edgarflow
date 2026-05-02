"""Thread-safe counters and ETA formatting for bulk ingest."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from edgar_edge.progress import format_duration, progress_step


@dataclass
class IngestCounters:
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    windows_done: int = 0
    windows_total: int = 0
    discovered: int = 0
    downloaded: int = 0
    parsed: int = 0
    skipped: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    raw_transaction_rows: int = 0
    started_mono: float = field(default_factory=time.monotonic)
    bulk_target: int = 0
    bulk_started_mono: float | None = None

    def add_rows(self, n: int) -> None:
        with self._lock:
            self.raw_transaction_rows += n

    def begin_bulk_phase(self, pending_count: int) -> None:
        with self._lock:
            self.bulk_target = pending_count
            self.bulk_started_mono = time.monotonic()

    def inc(self, name: str, delta: int = 1) -> None:
        with self._lock:
            cur = getattr(self, name)
            setattr(self, name, cur + delta)

    def snapshot(self) -> dict[str, int | float]:
        with self._lock:
            return {
                "windows_done": self.windows_done,
                "windows_total": self.windows_total,
                "discovered": self.discovered,
                "downloaded": self.downloaded,
                "parsed": self.parsed,
                "skipped": self.skipped,
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
                "raw_transaction_rows": self.raw_transaction_rows,
                "bulk_target": self.bulk_target,
            }

    def filings_done(self) -> int:
        with self._lock:
            return self.parsed + self.skipped

    def filings_total(self) -> int:
        with self._lock:
            return self.discovered

    def throughput_filings_per_sec(self) -> float:
        anchor = getattr(self, "bulk_started_mono", None)
        anchor = anchor if anchor is not None else self.started_mono
        elapsed = max(time.monotonic() - anchor, 1e-6)
        with self._lock:
            done = self.parsed + self.skipped
        return done / elapsed


def format_eta_seconds(remaining_seconds: float | None) -> str:
    if remaining_seconds is None:
        return "n/a"
    if remaining_seconds <= 0 or remaining_seconds > 86400 * 365:
        return "unknown"
    return format_duration(remaining_seconds)


def estimate_eta_seconds(counters: IngestCounters) -> float | None:
    """ETA for the bulk XML phase using completions this session versus bulk_target."""
    with counters._lock:
        target = int(counters.bulk_target)
        done = counters.parsed + counters.skipped
        anchor_mono = counters.bulk_started_mono
    if anchor_mono is None:
        return None
    elapsed = max(time.monotonic() - anchor_mono, 1e-6)
    if target <= 0 or done <= 0:
        return None
    rate = done / elapsed
    if rate <= 0:
        return None
    remaining = max(target - done, 0)
    return remaining / rate


class HeartbeatReporter:
    def __init__(self, counters: IngestCounters, interval_seconds: float = 5.0):
        self.counters = counters
        self.interval_seconds = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, label: str) -> None:
        self._stop.clear()

        def _run():
            while not self._stop.wait(self.interval_seconds):
                eta = estimate_eta_seconds(self.counters)
                eta_txt = format_eta_seconds(eta)
                sp = self.counters.snapshot()
                fps = self.counters.throughput_filings_per_sec()
                done_bulk = sp["parsed"] + sp["skipped"]
                tgt = int(sp["bulk_target"] or 0)
                bulk_frac = f"{done_bulk}/{tgt}" if tgt else f"{done_bulk}/?"
                progress_step(
                    f"[heartbeat:{label}] windows {sp['windows_done']}/{sp['windows_total']} | "
                    f"discovered={sp['discovered']} | "
                    f"bulk_xml {bulk_frac} | "
                    f"downloaded≈{sp['downloaded']} | parsed={sp['parsed']} | skipped={sp['skipped']} | "
                    f"cache_hit/miss={sp['cache_hits']}/{sp['cache_misses']} | "
                    f"rows={sp['raw_transaction_rows']} | {fps:.2f} filings/s | ETA~{eta_txt}"
                )

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=0.5)
            self._thread = None
