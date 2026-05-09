import pytest
from pathlib import Path

from edgar_edge.config import Settings
from edgar_edge.scan import daily as daily_mod
from edgar_edge.scan.daily import _latest_model_dir


def test_scan_fails_loud_without_trained_models(tmp_path):
    settings = Settings(sec_user_agent="test-agent", model_dir=tmp_path / "models")
    with pytest.raises(RuntimeError, match="No trained models found"):
        _latest_model_dir(settings)


def test_scan_writes_empty_payload_without_fallback(tmp_path):
    settings = Settings(sec_user_agent="test-agent", model_dir=tmp_path / "models", data_dir=tmp_path / "data")
    latest = settings.model_dir / "latest"
    latest.mkdir(parents=True)
    (latest / "placeholder.txt").write_text("ok")
    payload_path = Path(tmp_path / "out.json")

    def _empty_build(start, end, settings, ingest_options=None):
        pd = __import__("pandas")
        return pd.DataFrame(), {}, {}

    original = daily_mod.build_modeling_frame_for_window
    daily_mod.build_modeling_frame_for_window = _empty_build
    try:
        out_path = daily_mod.run_daily_scan("2024-01-15", 5, 0.35, payload_path, settings)
    finally:
        daily_mod.build_modeling_frame_for_window = original

    payload = __import__("json").loads(Path(out_path).read_text())
    assert payload["requested_date"] == "2024-01-15"
    assert payload["candidates"] == []
