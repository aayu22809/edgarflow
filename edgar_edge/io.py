"""Parquet IO helpers with schema metadata."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path

from edgar_edge._deps import require


def _meta_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".meta.json")


def _git_sha() -> str | None:
    try:
        output = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except Exception:
        return None
    return output.strip() or None


def resolve_single_path(pattern: str | Path) -> Path:
    path = Path(pattern)
    if any(char in str(path) for char in "*?[]"):
        matches = sorted(Path().glob(str(path)))
        if not matches:
            raise FileNotFoundError(f"No files matched pattern: {pattern}")
        return matches[-1]
    if not path.exists():
        raise FileNotFoundError(path)
    return path


def write_parquet(df, path: str | Path, schema_version: str = "v1", metadata: dict | None = None) -> Path:
    require("pyarrow")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)

    metadata = dict(metadata or {})
    meta_payload = {
        "schema_version": schema_version,
        "build_timestamp": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "git_sha": _git_sha(),
        "as_of_max": metadata.pop("as_of_max", None),
        "row_count": int(len(df)),
        "feature_list": metadata.pop("feature_list", []),
        "label_list": metadata.pop("label_list", []),
    }
    meta_payload.update(metadata)
    _meta_path(path).write_text(json.dumps(meta_payload, indent=2))
    return path


def read_parquet(path: str | Path, expected_schema_version: str = "v1"):
    pd = require("pandas")
    path = resolve_single_path(path)
    meta = read_parquet_meta(path)
    schema_version = meta.get("schema_version")
    if schema_version != expected_schema_version:
        raise RuntimeError(
            f"Schema mismatch for {path}: expected {expected_schema_version}, got {schema_version}"
        )
    return pd.read_parquet(path)


def read_parquet_meta(path: str | Path) -> dict:
    path = resolve_single_path(path)
    meta_path = _meta_path(path)
    if not meta_path.exists():
        raise RuntimeError(f"Missing parquet metadata sidecar: {meta_path}")
    return json.loads(meta_path.read_text())
