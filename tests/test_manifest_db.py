"""Manifest DB resume and schema checks."""

import sqlite3

import pytest

from edgar_edge.ingest.manifest_db import MANIFEST_SCHEMA_KEY, MANIFEST_SCHEMA_VERSION, IngestManifest


def test_completed_pending_skip_on_rerun(tmp_path):
    mpath = tmp_path / "m.sqlite"
    man = IngestManifest(mpath)
    man.init_tables("2024-01-01", "2024-01-31", resume=True)
    man.upsert_discovery("0001-11-11", 123, "2024-01-02", "CoA")
    man.upsert_discovery("0002-22-22", 456, "2024-01-03", "CoB")
    assert len(man.list_pending_work_items()) == 2
    man.mark_parsed("0001-11-11", "0001-11-11.xml")
    pending = man.list_pending_work_items()
    assert len(pending) == 1
    assert pending[0][0] == "0002-22-22"
    man.close()


def test_schema_mismatch_fails(tmp_path):
    mpath = tmp_path / "legacy.sqlite"
    conn = sqlite3.connect(mpath)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO meta VALUES (?, ?)", (MANIFEST_SCHEMA_KEY, "old_version")
    )
    conn.execute(
        """
        CREATE TABLE filings (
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
    conn.commit()
    conn.close()
    man = IngestManifest(mpath)
    with pytest.raises(RuntimeError, match="schema mismatch"):
        man.init_tables("2024-01-01", "2024-01-31", resume=True)
    man.close()


def test_date_range_mismatch_fails(tmp_path):
    mpath = tmp_path / "m.sqlite"
    man = IngestManifest(mpath)
    man.init_tables("2024-01-01", "2024-01-31", resume=True)
    man.close()
    man2 = IngestManifest(mpath)
    with pytest.raises(RuntimeError, match="was built for"):
        man2.init_tables("2024-02-01", "2024-02-28", resume=True)
    man2.close()


def test_no_resume_clears_tables(tmp_path):
    mpath = tmp_path / "m.sqlite"
    man = IngestManifest(mpath)
    man.init_tables("2024-01-01", "2024-01-31", resume=True)
    man.upsert_discovery("0001-11-11", 123, "2024-01-02", "CoA")
    man.close()
    man2 = IngestManifest(mpath)
    man2.init_tables("2024-01-01", "2024-01-31", resume=False)
    assert man2.count_by_state() == {}
    man2.close()
