"""Mocked ingest (no SEC network required)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from edgar_edge.config import Settings
from edgar_edge.ingest import bulk_ingest as bi
from edgar_edge.ingest.bulk_ingest import IngestOptions, run_bulk_form4_ingest

from tests.test_form4_xml import MINIMAL_PURCHASE


class _DummyFiling:
    def __init__(self, cik: int, accession: str, fd: str, company: str = "TST"):
        self.cik = cik
        self.accession_number = accession
        self.accession_no = accession
        self.filing_date = fd
        self.company = company


@pytest.fixture
def patch_edgar(monkeypatch):
    edgar_mod = MagicMock()
    edgar_mod.set_identity = MagicMock()

    real_require = bi.require

    def _rq(name: str):
        if name == "edgar":
            return edgar_mod
        return real_require(name)

    monkeypatch.setattr(bi, "require", _rq)
    yield edgar_mod


def test_e2e_ingest_from_cached_xml(patch_edgar, tmp_path, monkeypatch):
    filings = [
        _DummyFiling(100, "0000000001-24-000001", "2024-01-10"),
        _DummyFiling(100, "0000000001-24-000002", "2024-01-11"),
    ]
    patch_edgar.get_filings.return_value = filings

    def _fake_download(client, *, sec_user_agent, cik, accession_no):
        return MINIMAL_PURCHASE

    monkeypatch.setattr(bi, "download_ownership_xml", _fake_download)

    settings = Settings(sec_user_agent="Dev dev@example.com", data_dir=tmp_path / "data")
    opts = IngestOptions(
        workers=4,
        resume=True,
        manifest_path=tmp_path / "manifest.sqlite",
        xml_cache_dir=tmp_path / "xml",
        window="monthly",
        max_retries=0,
    )
    rows, summary = run_bulk_form4_ingest("2024-01-01", "2024-01-31", settings, opts)
    assert len(rows) == 2  # two filings x one tx each (same ticker/dates replicated)
    assert summary["filings_parsed"] == 2
    assert summary["filings_skipped"] == 0
    xml_a = opts.xml_cache_dir / "0000000001-24-000001.xml"
    assert xml_a.is_file()


def test_one_download_failure_does_not_abort_batch(patch_edgar, tmp_path, monkeypatch):
    patch_edgar.get_filings.return_value = [
        _DummyFiling(200, "0000000009-24-000099", "2024-01-10"),
        _DummyFiling(201, "0000000008-24-000088", "2024-01-10"),
    ]

    def _dl(client, *, sec_user_agent, cik, accession_no):
        if "000099" in accession_no:
            raise ConnectionError("simulated flake")
        return MINIMAL_PURCHASE

    monkeypatch.setattr(bi, "download_ownership_xml", _dl)

    settings = Settings(sec_user_agent="Dev dev@example.com", data_dir=tmp_path / "data")
    opts = IngestOptions(
        workers=2,
        manifest_path=tmp_path / "manifest.sqlite",
        xml_cache_dir=tmp_path / "xml",
        max_retries=0,
    )
    rows, summary = run_bulk_form4_ingest("2024-01-01", "2024-01-31", settings, opts)
    assert summary["filings_skipped"] >= 1
    assert summary["filings_parsed"] >= 1
    assert len(rows) >= 1


def test_default_manifest_is_range_scoped(patch_edgar, tmp_path, monkeypatch):
    patch_edgar.get_filings.return_value = [_DummyFiling(300, "0000000007-24-000077", "2024-01-10")]

    def _fake_download(client, *, sec_user_agent, cik, accession_no):
        return MINIMAL_PURCHASE

    monkeypatch.setattr(bi, "download_ownership_xml", _fake_download)

    settings = Settings(sec_user_agent="Dev dev@example.com", data_dir=tmp_path / "data")
    rows_a, summary_a = run_bulk_form4_ingest("2024-01-01", "2024-01-07", settings)
    rows_b, summary_b = run_bulk_form4_ingest("2024-01-01", "2024-01-31", settings)

    assert rows_a
    assert rows_b
    assert summary_a["manifest_path"] != summary_b["manifest_path"]
    assert "2024-01-01_2024-01-07" in summary_a["manifest_path"]
    assert "2024-01-01_2024-01-31" in summary_b["manifest_path"]
