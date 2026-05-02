import pytest

from edgar_edge.config import Settings
from edgar_edge.scan.daily import _latest_model_dir


def test_scan_fails_loud_without_trained_models(tmp_path):
    settings = Settings(sec_user_agent="test-agent", model_dir=tmp_path / "models")
    with pytest.raises(RuntimeError, match="No trained models found"):
        _latest_model_dir(settings)
