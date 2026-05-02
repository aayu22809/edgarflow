"""Configuration for the edgar-edge pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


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
        sec_user_agent = os.getenv("SEC_USER_AGENT", "").strip()
        if require_sec_user_agent and not sec_user_agent:
            raise RuntimeError("SEC_USER_AGENT is required.")
        return cls(sec_user_agent=sec_user_agent)

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.model_dir, self.report_dir, self.output_dir):
            path.mkdir(parents=True, exist_ok=True)

