import os
from pathlib import Path

import pytest

from edgar_edge.config import (
    Settings,
    apply_edgar_rate_limit_default,
    load_repo_dotenv,
    repo_root,
)


def test_apply_edgar_rate_limit_default_only_if_unset(monkeypatch):
    monkeypatch.delenv("EDGAR_RATE_LIMIT_PER_SEC", raising=False)
    apply_edgar_rate_limit_default()
    assert os.environ.get("EDGAR_RATE_LIMIT_PER_SEC") == "4"
    apply_edgar_rate_limit_default()
    assert os.environ.get("EDGAR_RATE_LIMIT_PER_SEC") == "4"
    monkeypatch.setenv("EDGAR_RATE_LIMIT_PER_SEC", "6")
    apply_edgar_rate_limit_default()
    assert os.environ.get("EDGAR_RATE_LIMIT_PER_SEC") == "6"


def test_repo_root_points_to_workspace_root():
    root = repo_root()
    assert root.name == "porto"
    assert (root / "run.py").exists()


def test_load_repo_dotenv_returns_workspace_env_path():
    env_path = load_repo_dotenv()
    assert env_path == Path.cwd() / ".env"


def test_settings_from_env_has_actionable_error(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "")
    with pytest.raises(RuntimeError, match=r"Create .*\.env"):
        Settings.from_env(require_sec_user_agent=True)


def test_settings_from_env_allows_non_sec_commands_without_identity(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "")
    settings = Settings.from_env(require_sec_user_agent=False)
    assert settings.sec_user_agent == ""
