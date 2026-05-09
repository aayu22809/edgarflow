"""Concurrent Form 4 ingest: discovery + XML cache + direct XML parsing."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from edgar_edge._deps import require
from edgar_edge.config import Settings, apply_edgar_rate_limit_default
from edgar_edge.ingest.download_form4 import download_ownership_xml
from edgar_edge.ingest.form4_xml import extract_transactions_from_xml
from edgar_edge.ingest.manifest_db import IngestManifest
from edgar_edge.ingest.progress_hub import HeartbeatReporter, IngestCounters
from edgar_edge.ingest.windows import ingest_windows
from edgar_edge.progress import format_duration, live_status, progress_step


@dataclass
class IngestOptions:
    workers: int = 8
    resume: bool = True
    manifest_path: Path | None = None
    xml_cache_dir: Path | None = None
    window: str = "monthly"  # monthly | quarterly
    max_retries: int = 2  # extra attempts after the first failure


_tls = threading.local()


def _thread_client(sec_ua: str) -> httpx.Client:
    if getattr(_tls, "hc", None) is None:
        _tls.hc = httpx.Client(
            limits=httpx.Limits(max_keepalive_connections=32, max_connections=64),
            http2=False,
            timeout=httpx.Timeout(120.0, connect=30.0),
            headers={
                "User-Agent": sec_ua.strip(),
                "Accept-Encoding": "gzip, deflate",
            },
        )
    return _tls.hc


def _process_filing(
    item: tuple[str, int, str],
    *,
    settings: Settings,
    xml_cache_dir: Path,
    manifest: IngestManifest,
    manifest_lock: threading.Lock,
    max_retries: int,
    counters: IngestCounters,
) -> list[dict]:
    accession_no, cik_int, filing_date = item
    try:
        return _process_filing_impl(
            accession_no,
            cik_int,
            filing_date,
            settings=settings,
            xml_cache_dir=xml_cache_dir,
            manifest=manifest,
            manifest_lock=manifest_lock,
            max_retries=max_retries,
            counters=counters,
        )
    except Exception as exc:  # noqa: BLE001
        with manifest_lock:
            manifest.mark_skipped(accession_no, "worker_exception", f"{type(exc).__name__}: {exc}")
        counters.inc("skipped")
        return []


def _process_filing_impl(
    accession_no: str,
    cik_int: int,
    filing_date: str,
    *,
    settings: Settings,
    xml_cache_dir: Path,
    manifest: IngestManifest,
    manifest_lock: threading.Lock,
    max_retries: int,
    counters: IngestCounters,
) -> list[dict]:
    cache_path = xml_cache_dir / f"{accession_no}.xml"

    xml_text: str | None = None
    if cache_path.is_file() and cache_path.stat().st_size > 50:
        counters.inc("cache_hits")
        xml_text = cache_path.read_text(encoding="utf-8", errors="replace")
    else:
        counters.inc("cache_misses")
        client = _thread_client(settings.sec_user_agent)
        last_err: Exception | None = None
        attempts = max_retries + 1
        for attempt in range(attempts):
            try:
                xml_text = download_ownership_xml(
                    client,
                    sec_user_agent=settings.sec_user_agent,
                    cik=cik_int,
                    accession_no=accession_no,
                )
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(xml_text, encoding="utf-8")
                with manifest_lock:
                    manifest.set_xml_hint(accession_no, cache_path.name)
                break
            except Exception as exc:  # noqa: BLE001 — per-filing isolation
                last_err = exc
                time.sleep(0.35 * (attempt + 1))
        if xml_text is None:
            msg = f"{type(last_err).__name__}: {last_err}" if last_err else "download_failed"
            with manifest_lock:
                manifest.mark_skipped(accession_no, "download_failed", msg)
            counters.inc("skipped")
            return []

    counters.inc("downloaded")
    rows, skip_reason = extract_transactions_from_xml(
        xml_text,
        accession_no=accession_no,
        filed_at=filing_date,
    )
    if skip_reason:
        with manifest_lock:
            manifest.mark_skipped(accession_no, skip_reason, skip_reason)
        counters.inc("skipped")
        return []

    counters.add_rows(len(rows))
    with manifest_lock:
        manifest.mark_parsed(accession_no, xml_relpath=cache_path.name)
    counters.inc("parsed")
    return rows


def run_bulk_form4_ingest(
    start: str,
    end: str,
    settings: Settings,
    options: IngestOptions | None = None,
) -> tuple[list[dict], dict[str, Any]]:
    """Returns raw transaction dict rows plus an ingest-wide summary dictionary."""
    options = options or IngestOptions()
    apply_edgar_rate_limit_default()
    settings.ensure_dirs()
    manifest_path = Path(
        options.manifest_path
        or (settings.data_dir / "cache" / "ingest" / f"{start}_{end}" / "manifest.sqlite")
    )
    xml_cache_dir = Path(
        options.xml_cache_dir or (settings.data_dir / "cache" / "form4_xml")
    )
    xml_cache_dir.mkdir(parents=True, exist_ok=True)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest = IngestManifest(manifest_path)
    manifest_lock = threading.Lock()
    counters = IngestCounters()
    try:
        manifest.init_tables(start, end, resume=options.resume)

        windows = ingest_windows(start, end, options.window)
        counters.windows_total = len(windows)

        progress_step(f"Discovering filings: {options.window} windows={len(windows)}")
        rl = os.environ.get("EDGAR_RATE_LIMIT_PER_SEC", "?")
        progress_step(
            f"edgartools throttle: EDGAR_RATE_LIMIT_PER_SEC={rl} req/s "
            f"(raise if you combine other SEC scripts on the same IP)"
        )
        edgar = require("edgar")
        edgar.set_identity(settings.sec_user_agent)

        heartbeat_disc = HeartbeatReporter(counters, interval_seconds=5.0)
        heartbeat_disc.start("discover")

        for idx, (window_start, window_end) in enumerate(windows, start=1):
            label = f"{window_start}:{window_end}"
            with live_status(f"Fetching Form 4 index for {label}", interval_seconds=10.0):
                filings_obj = edgar.get_filings(form="4", filing_date=f"{window_start}:{window_end}")
                filings = list(filings_obj)

            for filing in filings:
                try:
                    cik_val = getattr(filing, "cik", None)
                    if cik_val is None:
                        continue
                    cik_int = int(cik_val)
                except Exception:  # noqa: BLE001
                    continue
                accession_no = getattr(filing, "accession_number", None) or getattr(
                    filing, "accession_no", None
                )
                if not accession_no:
                    continue
                fd = getattr(filing, "filing_date", "") or getattr(filing, "filed_at", "")
                company = getattr(filing, "company", None)
                manifest.upsert_discovery(str(accession_no), cik_int, str(fd), company)

            counts = manifest.count_by_state()
            counters.discovered = sum(counts.values())
            counters.windows_done = idx
            progress_step(
                f"Discover window {idx}/{len(windows)} -> filings_in_manifest≈{counters.discovered} "
                f"(this_window_filings={len(filings)}); continuing discovery"
            )

        heartbeat_disc.stop()
        counters.windows_done = counters.windows_total
        totals = manifest.count_by_state()
        counters.discovered = sum(totals.values())
        progress_step(f"Discover complete — filings tracked in manifest: {counters.discovered}")

        work_items = manifest.list_pending_work_items()
        counters.begin_bulk_phase(len(work_items))

        progress_step(
            f"Downloading + parsing XML: pending={len(work_items)} workers={options.workers} "
            f"retries_each={options.max_retries} cache_dir={xml_cache_dir}"
        )

        hb_bulk = HeartbeatReporter(counters, interval_seconds=5.0)
        hb_bulk.start("bulk_xml")

        all_rows: list[dict] = []
        if work_items:
            started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=max(1, options.workers)) as pool:
                futures = [
                    pool.submit(
                        _process_filing,
                        item,
                        settings=settings,
                        xml_cache_dir=xml_cache_dir,
                        manifest=manifest,
                        manifest_lock=manifest_lock,
                        max_retries=options.max_retries,
                        counters=counters,
                    )
                    for item in work_items
                ]
                for fut in as_completed(futures):
                    try:
                        chunk = fut.result()
                        all_rows.extend(chunk)
                    except Exception as exc:  # noqa: BLE001
                        progress_step(
                            f"[edge] Future resolution failed unexpectedly: {type(exc).__name__}: {exc}"
                        )

            elapsed_bulk = time.perf_counter() - started
            progress_step(
                f"Bulk XML stage wall time {format_duration(int(elapsed_bulk))} | "
                f"throughput≈{len(work_items) / max(elapsed_bulk, 1e-6):.2f} filings/s (if all attempted)"
            )

        hb_bulk.stop()

        final_counts = manifest.count_by_state()
        parsed_n = int(final_counts.get("parsed", 0))
        skipped_n = int(final_counts.get("skipped", 0))
        pending_n = int(final_counts.get("pending", 0))

        summary: dict[str, Any] = {
            "manifest_path": str(manifest_path.resolve()),
            "xml_cache_dir": str(xml_cache_dir.resolve()),
            "workers": options.workers,
            "window_mode": options.window,
            "max_retries": options.max_retries,
            "filings_discovered": counters.discovered,
            "filings_parsed": parsed_n,
            "filings_skipped": skipped_n,
            "filings_pending_residual": pending_n,
            "raw_transaction_rows": len(all_rows),
            "cache_hits": counters.cache_hits,
            "cache_misses": counters.cache_misses,
        }

        progress_step(
            "Ingest summary — "
            f"discovered={summary['filings_discovered']} parsed_manifest={parsed_n} "
            f"skipped={skipped_n} pending_residual={pending_n} rows={len(all_rows)} "
            f"cache_hit/miss={counters.cache_hits}/{counters.cache_misses}"
        )

        return all_rows, summary
    finally:
        manifest.close()
