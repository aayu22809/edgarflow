"""Training helpers with lazy heavy imports."""

from __future__ import annotations

import json
import shutil
from datetime import timedelta
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.io import read_parquet, read_parquet_meta, resolve_single_path
from edgar_edge.progress import progress_iter, progress_step


BUCKETS = ("micro", "small", "mid", "large")
SCAN_LABELS = ("label_1_pos", "label_21_pos", "label_21_big")


DEFAULT_XGB_PARAMS = {
    "max_depth": 4,
    "n_estimators": 600,
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_lambda": 1.0,
    "eval_metric": "aucpr",
}


def train_calibrated_classifier(x_train, y_train, x_calibration, y_calibration, params=None):
    xgboost = require("xgboost")
    sklearn_calibration = require("sklearn.calibration")
    sklearn_frozen = require("sklearn.frozen")

    params = dict(DEFAULT_XGB_PARAMS | (params or {}))
    positives = max(1, int(sum(y_train)))
    negatives = max(1, len(y_train) - positives)
    params["scale_pos_weight"] = negatives / positives

    model = xgboost.XGBClassifier(**params)
    model.fit(x_train, y_train)
    calibrated = sklearn_calibration.CalibratedClassifierCV(
        sklearn_frozen.FrozenEstimator(model),
        method="isotonic",
        cv=None,
    )
    calibrated.fit(x_calibration, y_calibration)
    return model, calibrated


def save_model_bundle(model, calibrated_model, feature_names: list[str], out_dir: Path, meta: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save_model(out_dir / "model.json")
    require("joblib").dump(calibrated_model, out_dir / "calibrator.joblib")
    meta_path = out_dir / "meta.json"
    meta_payload = dict(meta)
    meta_payload["feature_names"] = feature_names
    meta_path.write_text(json.dumps(meta_payload, indent=2))


def _calibration_curve_points(probabilities, targets, bins: int = 10) -> list[dict]:
    if len(probabilities) == 0:
        return []
    points = []
    step = max(1, len(probabilities) // bins)
    paired = sorted(zip(probabilities, targets), key=lambda item: item[0])
    for idx in range(0, len(paired), step):
        bucket = paired[idx : idx + step]
        probs = [item[0] for item in bucket]
        truth = [item[1] for item in bucket]
        points.append(
            {
                "pred_mean": float(sum(probs) / len(probs)),
                "observed_rate": float(sum(truth) / len(truth)),
            }
        )
    return points


def _support_labels(primary_label: str) -> list[str]:
    labels = []
    for label in (primary_label, *SCAN_LABELS):
        if label not in labels:
            labels.append(label)
    return labels


def _update_latest_symlink(target: Path, latest: Path) -> None:
    if latest.is_symlink() or latest.exists():
        if latest.is_dir() and not latest.is_symlink():
            shutil.rmtree(latest)
        else:
            latest.unlink()
    latest.parent.mkdir(parents=True, exist_ok=True)
    latest.symlink_to(target.resolve(), target_is_directory=True)


def train_from_table(table_path: str | Path, primary_label: str, out_dir: str | Path = "models"):
    pd = require("pandas")

    table_path = resolve_single_path(table_path)
    progress_step(f"Loading modeling table from {table_path}")
    table = read_parquet(table_path)
    meta = read_parquet_meta(table_path)
    feature_names = meta.get("feature_list", [])
    if not feature_names:
        raise RuntimeError("Modeling table metadata does not contain a feature list.")

    table["as_of_dt"] = pd.to_datetime(table["as_of_dt"])
    max_dt = table["as_of_dt"].max()
    calibration_cutoff = max_dt - timedelta(days=90)
    run_id = max_dt.strftime("%Y%m%d")
    run_dir = Path(out_dir) / run_id
    labels = _support_labels(primary_label)
    created_bundles = 0
    progress_step(f"Training run {run_id} across {len(BUCKETS)} market-cap buckets and {len(labels)} labels")

    for bucket in progress_iter(BUCKETS, "Training buckets", total=len(BUCKETS)):
        bucket_frame = table[table["market_cap_bucket"] == bucket].copy()
        if bucket_frame.empty:
            progress_step(f"Skipping bucket {bucket}: no rows")
            continue
        train_frame = bucket_frame[bucket_frame["as_of_dt"] < calibration_cutoff].copy()
        calibration_frame = bucket_frame[bucket_frame["as_of_dt"] >= calibration_cutoff].copy()
        if train_frame.empty or calibration_frame.empty:
            progress_step(f"Skipping bucket {bucket}: missing train or calibration slice")
            continue
        for label_name in progress_iter(labels, f"Labels for {bucket}", total=len(labels)):
            if label_name not in bucket_frame.columns:
                continue
            train_slice = train_frame.dropna(subset=[label_name]).copy()
            calibration_slice = calibration_frame.dropna(subset=[label_name]).copy()
            if train_slice.empty or calibration_slice.empty:
                progress_step(f"Skipping {bucket}/{label_name}: empty slice")
                continue
            if train_slice[label_name].nunique() < 2 or calibration_slice[label_name].nunique() < 2:
                progress_step(f"Skipping {bucket}/{label_name}: needs both classes in train and calibration")
                continue

            progress_step(
                f"Fitting {bucket}/{label_name} with {len(train_slice)} train rows and "
                f"{len(calibration_slice)} calibration rows"
            )
            x_train = train_slice[feature_names].fillna(0.0)
            y_train = train_slice[label_name].astype(int)
            x_calibration = calibration_slice[feature_names].fillna(0.0)
            y_calibration = calibration_slice[label_name].astype(int)

            model, calibrator = train_calibrated_classifier(
                x_train,
                y_train,
                x_calibration,
                y_calibration,
            )
            probabilities = calibrator.predict_proba(x_calibration)[:, 1]
            bundle_dir = run_dir / f"{bucket}_{label_name}"
            save_model_bundle(
                model,
                calibrator,
                feature_names,
                bundle_dir,
                meta={
                    "label": label_name,
                    "bucket": bucket,
                    "train_window": [
                        train_slice["as_of_dt"].min().isoformat(),
                        train_slice["as_of_dt"].max().isoformat(),
                    ],
                    "calibration_window": [
                        calibration_slice["as_of_dt"].min().isoformat(),
                        calibration_slice["as_of_dt"].max().isoformat(),
                    ],
                    "class_balance": float(y_train.mean()),
                    "training_row_count": int(len(train_slice)),
                    "calibration_curve_points": _calibration_curve_points(probabilities, y_calibration.tolist()),
                    "run_id": run_id,
                    "source_table": str(table_path),
                },
            )
            created_bundles += 1
    if created_bundles == 0:
        raise RuntimeError("Training produced no model bundles. Check class balance and bucket coverage.")
    _update_latest_symlink(run_dir, Path(out_dir) / "latest")
    progress_step(f"Training complete. Wrote {created_bundles} model bundles to {run_dir}")
    return run_dir


def load_model_bundle(models_dir: str | Path, bucket: str, label_name: str):
    xgboost = require("xgboost")
    joblib = require("joblib")
    bundle_dir = Path(models_dir) / f"{bucket}_{label_name}"
    if not bundle_dir.exists():
        return None, None, None
    model = xgboost.XGBClassifier()
    model.load_model(bundle_dir / "model.json")
    calibrator = joblib.load(bundle_dir / "calibrator.joblib")
    meta = json.loads((bundle_dir / "meta.json").read_text())
    return model, calibrator, meta


def score_frame(table, models_dir: str | Path, labels: list[str] | None = None):
    pd = require("pandas")

    labels = labels or list(SCAN_LABELS)
    scored = table.copy()
    for label_name in labels:
        scored[f"p_{label_name.replace('label_', '')}"] = None
    scored["model_run_id"] = None

    for bucket in BUCKETS:
        mask = scored["market_cap_bucket"] == bucket
        if not mask.any():
            continue
        bucket_frame = scored.loc[mask].copy()
        for label_name in labels:
            model, calibrator, meta = load_model_bundle(models_dir, bucket, label_name)
            if calibrator is None or meta is None:
                continue
            feature_names = meta["feature_names"]
            probabilities = calibrator.predict_proba(bucket_frame[feature_names].fillna(0.0))[:, 1]
            scored.loc[mask, f"p_{label_name.replace('label_', '')}"] = probabilities
            scored.loc[mask, "model_run_id"] = meta.get("run_id")
    return scored
