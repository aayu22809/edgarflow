"""SQLite-backed manifest with schema versioning."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path


MANIFEST_SCHEMA_KEY = "manifest_schema_version"
MANIFEST_SCHEMA_VERSION = "bulk_ingest_v1"


@dataclass
class ManifestRow:
    accession_no: str
    cik: int
    filing_date: str
    company: str | None
    state: str
    retry_count: int
    xml_relpath: str | None
    error_message: str | None
    skip_reason: str | None


class IngestManifest:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(path),
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def init_tables(self, start: str, end: str, resume: bool) -> None:
        with self._lock:
            cur = self._conn.cursor()
            had_meta = cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='meta'"
            ).fetchone()
            if not resume and had_meta:
                cur.execute("DROP TABLE IF EXISTS filings")
                cur.execute("DROP TABLE IF EXISTS meta")
                had_meta = None

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS filings (
                    accession_no TEXT PRIMARY KEY,
                    cik INTEGER NOT NULL,
                    filing_date TEXT NOT NULL,
                    company TEXT,
                    state TEXT NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    xml_relpath TEXT,
                    error_message TEXT,
                    skip_reason TEXT,
                    updated_at TEXT NOT NULL
                )
                """
            )
            try:
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_filings_state ON filings(state)"
                )
            except sqlite3.OperationalError:
                raise RuntimeError(
                    f"Incompatible legacy filings table under {self.path}. "
                    "Remove the manifest (--no-resume or delete file) before continuing."
                ) from None

            row_schema = cur.execute(
                "SELECT value FROM meta WHERE key = ?", (MANIFEST_SCHEMA_KEY,)
            ).fetchone()
            if row_schema:
                loaded = row_schema[0]
                if loaded != MANIFEST_SCHEMA_VERSION:
                    raise RuntimeError(
                        f"Ingest manifest schema mismatch at {self.path}: "
                        f"found {loaded}, expected {MANIFEST_SCHEMA_VERSION}. "
                        "Delete the manifest/cache, pass --manifest for a fresh path, or use --no-resume."
                    )
                db_start = cur.execute(
                    "SELECT value FROM meta WHERE key = ?", ("ingest_start",)
                ).fetchone()
                db_end = cur.execute("SELECT value FROM meta WHERE key = ?", ("ingest_end",)).fetchone()
                if db_start and db_end and (db_start[0] != start or db_end[0] != end):
                    raise RuntimeError(
                        f"Ingest manifest at {self.path} was built for "
                        f"{db_start[0]}..{db_end[0]}, but this run targets {start}..{end}. "
                        "Use --no-resume, a fresh --manifest, or wipe the ingest cache directory."
                    )
            elif resume and had_meta:
                raise RuntimeError(
                    f"Ingest manifest at {self.path} is missing `{MANIFEST_SCHEMA_KEY}`. "
                    "Remove file or resume with --no-resume."
                )

            cur.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                (MANIFEST_SCHEMA_KEY, MANIFEST_SCHEMA_VERSION),
            )
            cur.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("ingest_start", start),
            )
            cur.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("ingest_end", end),
            )

    def upsert_discovery(
        self,
        accession_no: str,
        cik: int,
        filing_date: str,
        company: str | None,
    ) -> None:
        import datetime as dtmod

        now = dtmod.datetime.now(dtmod.UTC).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO filings(
                    accession_no, cik, filing_date, company, state, retry_count,
                    xml_relpath, error_message, skip_reason, updated_at
                ) VALUES(?, ?, ?, ?, 'pending', 0, NULL, NULL, NULL, ?)
                """,
                (accession_no, cik, filing_date, company, now),
            )

    def fetch_row(self, accession_no: str) -> ManifestRow | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM filings WHERE accession_no = ?", (accession_no,)
            ).fetchone()
        if row is None:
            return None
        return ManifestRow(
            accession_no=row["accession_no"],
            cik=row["cik"],
            filing_date=row["filing_date"],
            company=row["company"],
            state=row["state"],
            retry_count=row["retry_count"],
            xml_relpath=row["xml_relpath"],
            error_message=row["error_message"],
            skip_reason=row["skip_reason"],
        )

    def count_by_state(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT state, COUNT(*) FROM filings GROUP BY state"
            ).fetchall()
        return {r[0]: r[1] for r in rows}

    def list_pending_work_items(self) -> list[tuple[str, int, str]]:
        """(accession, cik, filing_date) that still require download/parse."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT accession_no, cik, filing_date FROM filings
                WHERE state = 'pending'
                ORDER BY filing_date
                """
            ).fetchall()
        return [(r[0], int(r[1]), str(r[2])) for r in rows]

    def increment_retry_for(self, accession_no: str, error_detail: str) -> int:
        import datetime as dtmod

        now = dtmod.datetime.now(dtmod.UTC).isoformat()
        with self._lock:
            self._conn.execute(
                """
                UPDATE filings SET retry_count = retry_count + 1,
                    error_message = ?, updated_at = ?
                WHERE accession_no = ?
                """,
                (error_detail[:500], now, accession_no),
            )
            row = self._conn.execute(
                "SELECT retry_count FROM filings WHERE accession_no = ?",
                (accession_no,),
            ).fetchone()
        return int(row[0]) if row else 0

    def mark_parsed(self, accession_no: str, xml_relpath: str | None = None) -> None:
        import datetime as dtmod

        now = dtmod.datetime.now(dtmod.UTC).isoformat()
        with self._lock:
            if xml_relpath:
                self._conn.execute(
                    """
                    UPDATE filings SET state='parsed', xml_relpath=?,
                        error_message=NULL, skip_reason=NULL, updated_at=?
                    WHERE accession_no = ?
                    """,
                    (xml_relpath, now, accession_no),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE filings SET state='parsed', error_message=NULL,
                        skip_reason=NULL, updated_at=?
                    WHERE accession_no = ?
                    """,
                    (now, accession_no),
                )

    def mark_skipped(self, accession_no: str, reason: str, err_detail: str | None = None) -> None:
        import datetime as dtmod

        now = dtmod.datetime.now(dtmod.UTC).isoformat()
        detail = (err_detail or reason)[:500]
        reason_short = reason[:200]
        with self._lock:
            self._conn.execute(
                """
                UPDATE filings SET state='skipped', skip_reason=?, error_message=?,
                    updated_at=?
                WHERE accession_no = ?
                """,
                (reason_short, detail, now, accession_no),
            )

    def set_xml_hint(self, accession_no: str, xml_relpath: str) -> None:
        import datetime as dtmod

        now = dtmod.datetime.now(dtmod.UTC).isoformat()
        with self._lock:
            self._conn.execute(
                "UPDATE filings SET xml_relpath=?, updated_at=? WHERE accession_no=?",
                (xml_relpath, now, accession_no),
            )
