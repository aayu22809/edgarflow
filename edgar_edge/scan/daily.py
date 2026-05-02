"""Daily scan command helpers."""

from __future__ import annotations

import json
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.config import Settings
from edgar_edge.io import read_parquet, read_parquet_meta
from edgar_edge.model.train import load_model_bundle, score_frame

DISCLAIMER = (
    "Published edge for this method is ~5–10% excess return over 21 days at the "
    "strategy level, not per trade. No daily 20% promises. Do not size positions "
    "based on p_1_pos."
)


def rank_candidates(rows: list[dict], top: int, min_prob: float) -> list[dict]:
    filtered = [row for row in rows if float(row.get("p_21_big") or 0.0) >= min_prob]
    filtered.sort(
        key=lambda row: (
            float(row.get("p_21_big") or 0.0),
            float(row.get("cluster_value_5d") or 0.0),
            float(row.get("n_prior_buys_2y") or 0.0),
        ),
        reverse=True,
    )
    return filtered[:top]


def write_scan_output(rows: list[dict], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": rows[0].get("generated_at") if rows else None,
        "disclaimer": DISCLAIMER,
        "candidates": rows,
    }
    out_path.write_text(json.dumps(payload, indent=2))
    return out_path


def _latest_model_dir(settings: Settings) -> Path:
    latest = settings.model_dir / "latest"
    if not latest.exists():
        raise RuntimeError("No trained models found. Run `edge train` first.")
    if latest.is_symlink():
        resolved = latest.resolve()
    else:
        resolved = latest
    if not any(resolved.iterdir()):
        raise RuntimeError("No trained models found. Run `edge train` first.")
    return resolved


def _top_shap_features(row: dict, models_dir: Path, bucket: str, label_name: str) -> list[dict]:
    pd = require("pandas")
    xgboost = require("xgboost")

    model, _, meta = load_model_bundle(models_dir, bucket, label_name)
    if model is None or meta is None:
        return []
    feature_names = meta["feature_names"]
    frame = pd.DataFrame([{name: row.get(name) for name in feature_names}]).fillna(0.0)
    contribs = model.get_booster().predict(xgboost.DMatrix(frame), pred_contribs=True)[0][:-1]
    features = []
    for name, value, contribution in zip(feature_names, frame.iloc[0].tolist(), contribs):
        features.append(
            {
                "name": name,
                "value": float(value),
                "contribution": float(contribution),
            }
        )
    features.sort(key=lambda item: abs(item["contribution"]), reverse=True)
    return features[:5]


def run_daily_scan(scan_date: str, top: int, min_prob: float, out_path: str | Path, settings: Settings):
    pd = require("pandas")

    models_dir = _latest_model_dir(settings)
    table_paths = sorted((settings.data_dir / "processed").glob("modeling_table_*.parquet"))
    if not table_paths:
        raise RuntimeError("No modeling table found. Run `edge ingest` first.")
    table_path = table_paths[-1]
    table = read_parquet(table_path)
    _ = read_parquet_meta(table_path)
    table["filed_at_dt"] = pd.to_datetime(table["filed_at"])
    requested = pd.Timestamp.utcnow().normalize().date() if scan_date == "today" else pd.Timestamp(scan_date).date()
    daily = table[table["entry_date"] == str(requested)].copy()
    if daily.empty and scan_date == "today":
        latest_date = pd.to_datetime(table["entry_date"]).dt.date.max()
        daily = table[pd.to_datetime(table["entry_date"]).dt.date == latest_date].copy()
    if daily.empty:
        return write_scan_output([], Path(out_path))

    scored = score_frame(daily, models_dir, labels=["label_21_big", "label_21_pos", "label_1_pos"])
    ranked = rank_candidates(scored.to_dict("records"), top=top, min_prob=min_prob)
    payload_rows = []
    for row in ranked:
        bucket = row.get("market_cap_bucket")
        payload_rows.append(
            {
                "ticker": row.get("ticker"),
                "filed_at": row.get("filed_at"),
                "strategy": "v1_honest",
                "p_21_big": row.get("p_21_big"),
                "p_21_pos": row.get("p_21_pos"),
                "p_1_pos": row.get("p_1_pos"),
                "top_5_shap_features": _top_shap_features(row, models_dir, bucket, "label_21_big"),
                "cluster": {
                    "n_insiders": row.get("cluster_size_5d"),
                    "total_value": row.get("cluster_value_5d"),
                    "ceo_present": row.get("cluster_has_ceo_5d"),
                    "cfo_present": row.get("cluster_has_cfo_5d"),
                },
                "dist_from_52w_high": row.get("dist_from_52w_high"),
                "market_cap_bucket": bucket,
                "dollar_volume_20d_median": row.get("dollar_volume_20d_median"),
                "model_run_id": row.get("model_run_id"),
                "generated_at": pd.Timestamp.utcnow().isoformat(),
            }
        )
    return write_scan_output(payload_rows, Path(out_path))
