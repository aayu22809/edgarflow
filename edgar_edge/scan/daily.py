"""Daily scan command helpers."""

from __future__ import annotations

import json
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.config import Settings
from edgar_edge.ingest.bulk_ingest import IngestOptions
from edgar_edge.ingest.persist import build_modeling_frame_for_window
from edgar_edge.model.train import load_model_bundle, score_frame

DISCLAIMER = (
    "Published edge for this method is ~5–10% excess return over 21 days at the "
    "strategy level, not per trade. No daily 20% promises. Do not size positions "
    "based on p_1_pos."
)


def rank_candidates(rows: list[dict], top: int, min_prob: float) -> list[dict]:
    filtered = [
        row
        for row in rows
        if row.get("scan_skip_reason") is None and float(row.get("p_21_big") or 0.0) >= min_prob
    ]
    filtered.sort(
        key=lambda row: (
            float(row.get("p_21_big") or 0.0),
            float(row.get("cluster_value_5d") or 0.0),
            float(row.get("n_prior_buys_2y") or 0.0),
        ),
        reverse=True,
    )
    return filtered[:top]


def _markdown_path(out_path: Path) -> Path:
    return out_path.with_suffix(".md")


def write_scan_output(payload: dict, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2))
    markdown = [
        "# edgar-edge daily scan",
        "",
        f"- Generated at: {payload.get('generated_at')}",
        f"- Requested date: {payload.get('requested_date')}",
        f"- Candidate count: {len(payload.get('candidates', []))}",
        f"- Missing primary-model rows: {payload.get('summary', {}).get('missing_primary_rows', 0)}",
        "",
        DISCLAIMER,
    ]
    candidates = payload.get("candidates", [])
    if candidates:
        markdown.append("")
        for row in candidates:
            markdown.append(
                f"- {row.get('ticker')}: p_21_big={row.get('p_21_big'):.4f} "
                f"p_21_pos={row.get('p_21_pos') if row.get('p_21_pos') is not None else 'null'} "
                f"p_1_pos={row.get('p_1_pos') if row.get('p_1_pos') is not None else 'null'}"
            )
    _markdown_path(out_path).write_text("\n".join(markdown))
    return out_path


def _latest_model_dir(settings: Settings) -> Path:
    latest = settings.model_dir / "latest"
    if not latest.exists():
        raise RuntimeError("No trained models found. Run `edge train` first.")
    resolved = latest.resolve() if latest.is_symlink() else latest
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
    medians = meta.get("feature_medians", {})
    frame = pd.DataFrame([{name: row.get(name) for name in feature_names}]).fillna(value=medians)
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


def _scan_ingest_options(settings: Settings, scan_date: str) -> IngestOptions:
    scan_root = settings.data_dir / "cache" / "scan" / scan_date
    return IngestOptions(
        manifest_path=scan_root / "manifest.sqlite",
        xml_cache_dir=scan_root / "form4_xml",
        resume=True,
    )


def _empty_payload(requested_date: str, summary: dict | None = None) -> dict:
    pd = require("pandas")
    return {
        "generated_at": pd.Timestamp.utcnow().isoformat(),
        "requested_date": requested_date,
        "disclaimer": DISCLAIMER,
        "summary": summary or {
            "missing_primary_rows": 0,
            "missing_optional_rows": {"label_21_pos": 0, "label_1_pos": 0},
        },
        "candidates": [],
    }


def run_daily_scan(scan_date: str, top: int, min_prob: float, out_path: str | Path, settings: Settings):
    pd = require("pandas")

    requested = pd.Timestamp.utcnow().normalize().date() if scan_date == "today" else pd.Timestamp(scan_date).date()
    requested_str = str(requested)
    models_dir = _latest_model_dir(settings)
    frame, _, _ = build_modeling_frame_for_window(
        requested_str,
        requested_str,
        settings,
        ingest_options=_scan_ingest_options(settings, requested_str),
    )
    if frame.empty:
        return write_scan_output(_empty_payload(requested_str), Path(out_path))

    scored, summary = score_frame(frame, models_dir, labels=["label_21_big", "label_21_pos", "label_1_pos"])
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
            }
        )

    payload = {
        "generated_at": pd.Timestamp.utcnow().isoformat(),
        "requested_date": requested_str,
        "disclaimer": DISCLAIMER,
        "summary": summary,
        "candidates": payload_rows,
    }
    return write_scan_output(payload, Path(out_path))
