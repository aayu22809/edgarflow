"""Configuration for the edgar-edge pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def apply_edgar_rate_limit_default() -> None:
    """
    SEC fair-access guideline is ≤10 HTTP requests/sec per IP across all scripts.
    The `edgar` package reads EDGAR_RATE_LIMIT_PER_SEC when edgar.httpclient is
    imported (defaults to 9 in upstream), which is easy to exceed with other traffic.
    """
    os.environ.setdefault("EDGAR_RATE_LIMIT_PER_SEC", "4")


def load_repo_dotenv() -> Path:
    env_path = repo_root() / ".env"
    load_dotenv(dotenv_path=env_path, override=False)
    apply_edgar_rate_limit_default()
    return env_path


@dataclass(frozen=True)
class Settings:
    sec_user_agent: str
    data_dir: Path = Path("data")
    model_dir: Path = Path("models")
    report_dir: Path = Path("reports")
    output_dir: Path = Path("out")
    min_transaction_value: float = 25_000.0
    min_median_dollar_volume: float = 500_000.0

    @classmethod
    def from_env(cls, require_sec_user_agent: bool = True) -> "Settings":
        env_path = load_repo_dotenv()
        sec_user_agent = os.getenv("SEC_USER_AGENT", "").strip()
        if require_sec_user_agent and not sec_user_agent:
            raise RuntimeError(
                "SEC_USER_AGENT is required for SEC Edgar requests. "
                f"Create {env_path} with a line like: "
                'SEC_USER_AGENT="Your Name your@email.com"'
            )
        return cls(sec_user_agent=sec_user_agent)

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.model_dir, self.report_dir, self.output_dir):
            path.mkdir(parents=True, exist_ok=True)
