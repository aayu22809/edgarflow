from edgar_edge.ingest.progress_hub import (
    IngestCounters,
    estimate_eta_seconds,
    format_eta_seconds,
)


def test_format_eta_accepts_none():
    assert format_eta_seconds(None) == "n/a"


def test_estimate_eta_zero_progress_no_crash():
    c = IngestCounters()
    assert estimate_eta_seconds(c) is None
    c.begin_bulk_phase(10)
    assert estimate_eta_seconds(c) is None
