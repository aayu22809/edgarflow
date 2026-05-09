"""Training helpers with persisted bundles and walk-forward artifacts."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.io import read_parquet, read_parquet_meta, resolve_single_path, write_parquet
from edgar_edge.model.walk_forward import WalkForwardFold, generate_walk_forward_folds
from edgar_edge.progress import progress_iter, progress_step


BUCKETS = ("micro", "small", "mid", "large")
SCAN_LABELS = ("label_1_pos", "label_21_pos", "label_21_big")
REPORT_ROOT = Path("reports") / "walkforward"


DEFAULT_XGB_PARAMS = {
    "max_depth": 4,
    "n_estimators": 600,
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_lambda": 1.0,
    "eval_metric": "aucpr",
}


class HeldOutIsotonicCalibrator:
    def __init__(self, model, isotonic_model):
        self.model = model
        self.isotonic_model = isotonic_model

    def predict_proba(self, x_frame):
        numpy = require("numpy")
        base_prob = self.model.predict_proba(x_frame)[:, 1]
        calibrated = self.isotonic_model.predict(base_prob)
        calibrated = numpy.clip(calibrated, 0.0, 1.0)
        return numpy.column_stack([1.0 - calibrated, calibrated])


def train_calibrated_classifier(x_train, y_train, x_calibration, y_calibration, params=None):
    xgboost = require("xgboost")
    sklearn_isotonic = require("sklearn.isotonic")

    params = dict(DEFAULT_XGB_PARAMS | (params or {}))
    positives = max(1, int(sum(y_train)))
    negatives = max(1, len(y_train) - positives)
    params["scale_pos_weight"] = negatives / positives

    model = xgboost.XGBClassifier(**params)
    model.fit(x_train, y_train)
    isotonic = sklearn_isotonic.IsotonicRegression(
        out_of_bounds="clip",
    )
    base_prob = model.predict_proba(x_calibration)[:, 1]
    isotonic.fit(base_prob, y_calibration)
    calibrated = HeldOutIsotonicCalibrator(model, isotonic)
    return model, calibrated


def _feature_medians(frame, feature_names: list[str]) -> dict[str, float]:
    medians = {}
    for name in feature_names:
        series = frame[name]
        value = series.median()
        medians[name] = 0.0 if value is None or series.dropna().empty else float(value)
    return medians


def _fill_features(frame, feature_names: list[str], medians: dict[str, float]):
    return frame[feature_names].fillna(value={name: medians.get(name, 0.0) for name in feature_names})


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


def _run_id() -> str:
    return datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")


def _top_k_precision(y_true, y_prob, k: int) -> float:
    if len(y_true) == 0:
        return 0.0
    pairs = sorted(zip(y_prob, y_true), reverse=True)
    top = pairs[: min(k, len(pairs))]
    if not top:
        return 0.0
    return float(sum(item[1] for item in top) / len(top))


def _label_metrics(y_true, y_prob) -> dict:
    sklearn_metrics = require("sklearn.metrics")
    if len(y_true) == 0:
        return {
            "row_count": 0,
            "roc_auc": None,
            "pr_auc": None,
            "brier": None,
            "precision_at_1": None,
            "precision_at_3": None,
            "precision_at_5": None,
        }
    metrics = {
        "row_count": int(len(y_true)),
        "brier": float(sklearn_metrics.brier_score_loss(y_true, y_prob)),
        "precision_at_1": _top_k_precision(y_true, y_prob, 1),
        "precision_at_3": _top_k_precision(y_true, y_prob, 3),
        "precision_at_5": _top_k_precision(y_true, y_prob, 5),
    }
    if len(set(y_true)) >= 2:
        metrics["roc_auc"] = float(sklearn_metrics.roc_auc_score(y_true, y_prob))
        metrics["pr_auc"] = float(sklearn_metrics.average_precision_score(y_true, y_prob))
    else:
        metrics["roc_auc"] = None
        metrics["pr_auc"] = None
    return metrics


def _write_metrics_json(path: Path, metrics: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metrics, indent=2))


def _write_run_manifest(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2))


def load_run_manifest(models_dir: str | Path) -> dict:
    manifest_path = Path(models_dir) / "run_manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"Missing run manifest: {manifest_path}")
    return json.loads(manifest_path.read_text())


def _fold_record(fold_id: int, bucket: str, label_name: str, fold: WalkForwardFold, test_slice, probabilities) -> dict:
    targets = test_slice[label_name].astype(int).tolist()
    metrics = _label_metrics(targets, probabilities.tolist())
    return {
        "fold_id": fold_id,
        "bucket": bucket,
        "label": label_name,
        "train_start": fold.train_start.isoformat(),
        "train_end": fold.train_end.isoformat(),
        "calibration_end": fold.calibration_end.isoformat(),
        "test_end": fold.test_end.isoformat(),
        **metrics,
    }


def _build_walk_forward_predictions(table, feature_names: list[str], labels: list[str], run_id: str):
    pd = require("pandas")

    scored = table.copy()
    scored["model_run_id"] = run_id
    scored["fold_id"] = None
    for label_name in labels:
        scored[f"p_{label_name.replace('label_', '')}"] = None

    min_dt = pd.to_datetime(scored["as_of_dt"]).min().to_pydatetime()
    max_dt = pd.to_datetime(scored["as_of_dt"]).max().to_pydatetime() + timedelta(days=1)
    folds = generate_walk_forward_folds(start=min_dt, end=max_dt)
    fold_rows = []
    progress_step(f"Walk-forward scoring across {len(folds)} folds")

    for fold_idx, fold in enumerate(progress_iter(folds, "Walk-forward folds", total=len(folds))):
        train_mask = (scored["as_of_dt"] >= fold.train_start) & (scored["as_of_dt"] < fold.train_end)
        calibration_mask = (scored["as_of_dt"] >= fold.train_end) & (
            scored["as_of_dt"] < fold.calibration_end
        )
        test_mask = (scored["as_of_dt"] >= fold.calibration_end) & (scored["as_of_dt"] < fold.test_end)
        for bucket in BUCKETS:
            bucket_mask = scored["market_cap_bucket"] == bucket
            for label_name in labels:
                train_slice = scored.loc[train_mask & bucket_mask].dropna(subset=[label_name]).copy()
                calibration_slice = scored.loc[calibration_mask & bucket_mask].dropna(subset=[label_name]).copy()
                test_slice = scored.loc[test_mask & bucket_mask].dropna(subset=[label_name]).copy()
                if train_slice.empty or calibration_slice.empty or test_slice.empty:
                    continue
                if train_slice[label_name].nunique() < 2 or calibration_slice[label_name].nunique() < 2:
                    continue

                medians = _feature_medians(train_slice, feature_names)
                model, calibrator = train_calibrated_classifier(
                    _fill_features(train_slice, feature_names, medians),
                    train_slice[label_name].astype(int),
                    _fill_features(calibration_slice, feature_names, medians),
                    calibration_slice[label_name].astype(int),
                )
                probabilities = calibrator.predict_proba(
                    _fill_features(test_slice, feature_names, medians)
                )[:, 1]
                scored.loc[test_slice.index, f"p_{label_name.replace('label_', '')}"] = probabilities
                scored.loc[test_slice.index, "fold_id"] = fold_idx
                fold_rows.append(_fold_record(fold_idx, bucket, label_name, fold, test_slice, probabilities))

    folds_frame = pd.DataFrame(fold_rows)
    oof = scored.dropna(subset=["p_21_big"]).copy()
    return folds_frame, oof


def _overall_walk_forward_metrics(oof_frame, labels: list[str]) -> dict:
    metrics = {"labels": {}, "row_count": int(len(oof_frame))}
    for label_name in labels:
        prob_col = f"p_{label_name.replace('label_', '')}"
        slice_frame = oof_frame.dropna(subset=[label_name, prob_col]).copy()
        if slice_frame.empty:
            metrics["labels"][label_name] = {"row_count": 0}
            continue
        metrics["labels"][label_name] = _label_metrics(
            slice_frame[label_name].astype(int).tolist(),
            slice_frame[prob_col].astype(float).tolist(),
        )
    return metrics


def _train_live_bundles(table, feature_names: list[str], labels: list[str], table_path: Path, run_dir: Path, run_id: str):
    pd = require("pandas")

    table = table.copy()
    table["as_of_dt"] = pd.to_datetime(table["as_of_dt"])
    max_dt = table["as_of_dt"].max()
    calibration_cutoff = max_dt - timedelta(days=90)
    created_bundles = 0
    bundle_statuses = []

    progress_step(f"Training live bundles across {len(BUCKETS)} market-cap buckets and {len(labels)} labels")
    for bucket in progress_iter(BUCKETS, "Training buckets", total=len(BUCKETS)):
        bucket_frame = table[table["market_cap_bucket"] == bucket].copy()
        if bucket_frame.empty:
            for label_name in labels:
                bundle_statuses.append({"bucket": bucket, "label": label_name, "status": "skipped", "reason": "no_rows"})
            continue
        train_frame = bucket_frame[bucket_frame["as_of_dt"] < calibration_cutoff].copy()
        calibration_frame = bucket_frame[bucket_frame["as_of_dt"] >= calibration_cutoff].copy()
        for label_name in labels:
            if train_frame.empty or calibration_frame.empty:
                bundle_statuses.append(
                    {"bucket": bucket, "label": label_name, "status": "skipped", "reason": "missing_train_or_calibration"}
                )
                continue
            train_slice = train_frame.dropna(subset=[label_name]).copy()
            calibration_slice = calibration_frame.dropna(subset=[label_name]).copy()
            if train_slice.empty or calibration_slice.empty:
                bundle_statuses.append({"bucket": bucket, "label": label_name, "status": "skipped", "reason": "empty_label_slice"})
                continue
            if train_slice[label_name].nunique() < 2 or calibration_slice[label_name].nunique() < 2:
                bundle_statuses.append({"bucket": bucket, "label": label_name, "status": "skipped", "reason": "needs_both_classes"})
                continue

            medians = _feature_medians(train_slice, feature_names)
            model, calibrator = train_calibrated_classifier(
                _fill_features(train_slice, feature_names, medians),
                train_slice[label_name].astype(int),
                _fill_features(calibration_slice, feature_names, medians),
                calibration_slice[label_name].astype(int),
            )
            probabilities = calibrator.predict_proba(
                _fill_features(calibration_slice, feature_names, medians)
            )[:, 1]
            bundle_dir = run_dir / f"{bucket}_{label_name}"
            save_model_bundle(
                model,
                calibrator,
                feature_names,
                bundle_dir,
                meta={
                    "run_id": run_id,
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
                    "class_balance": float(train_slice[label_name].mean()),
                    "training_row_count": int(len(train_slice)),
                    "calibration_curve_points": _calibration_curve_points(probabilities, calibration_slice[label_name].astype(int).tolist()),
                    "feature_medians": medians,
                    "source_modeling_table": str(table_path),
                },
            )
            created_bundles += 1
            bundle_statuses.append({"bucket": bucket, "label": label_name, "status": "created", "path": str(bundle_dir)})

    if created_bundles == 0:
        raise RuntimeError("Training produced no model bundles. Check class balance and bucket coverage.")
    return bundle_statuses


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
    labels = _support_labels(primary_label)
    run_id = _run_id()
    run_dir = Path(out_dir) / run_id
    walkforward_dir = REPORT_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    walkforward_dir.mkdir(parents=True, exist_ok=True)

    bundle_statuses = _train_live_bundles(table, feature_names, labels, table_path, run_dir, run_id)
    folds_frame, oof_frame = _build_walk_forward_predictions(table, feature_names, labels, run_id)
    if oof_frame.empty:
        raise RuntimeError("Walk-forward training produced no out-of-fold predictions.")

    folds_path = write_parquet(
        folds_frame,
        walkforward_dir / "folds.parquet",
        metadata={"feature_list": [], "label_list": labels, "source_modeling_table": str(table_path)},
    )
    oof_path = write_parquet(
        oof_frame,
        walkforward_dir / "oof_predictions.parquet",
        metadata={"feature_list": feature_names, "label_list": labels, "source_modeling_table": str(table_path)},
    )
    metrics = _overall_walk_forward_metrics(oof_frame, labels)
    _write_metrics_json(walkforward_dir / "metrics.json", metrics)

    run_manifest = {
        "run_id": run_id,
        "primary_label": primary_label,
        "expected_scan_labels": list(SCAN_LABELS),
        "bundle_statuses": bundle_statuses,
        "source_modeling_table": str(table_path),
        "walkforward_report_dir": str(walkforward_dir.resolve()),
        "walkforward_artifacts": {
            "folds_parquet": str(folds_path.resolve()),
            "oof_predictions_parquet": str(oof_path.resolve()),
            "metrics_json": str((walkforward_dir / "metrics.json").resolve()),
        },
    }
    _write_run_manifest(run_dir / "run_manifest.json", run_manifest)
    _update_latest_symlink(run_dir, Path(out_dir) / "latest")
    progress_step(f"Training complete. Wrote model bundles to {run_dir}")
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
    labels = labels or list(SCAN_LABELS)
    scored = table.copy()
    summary = {
        "missing_primary_rows": 0,
        "missing_optional_rows": {label: 0 for label in labels if label != "label_21_big"},
    }
    for label_name in labels:
        scored[f"p_{label_name.replace('label_', '')}"] = None
    scored["model_run_id"] = None
    scored["scan_skip_reason"] = None

    for bucket in BUCKETS:
        mask = scored["market_cap_bucket"] == bucket
        if not mask.any():
            continue
        bucket_frame = scored.loc[mask].copy()
        primary_model, primary_calibrator, primary_meta = load_model_bundle(models_dir, bucket, "label_21_big")
        if primary_calibrator is None or primary_meta is None:
            scored.loc[mask, "scan_skip_reason"] = "missing_primary_model"
            summary["missing_primary_rows"] += int(mask.sum())
            continue

        for label_name in labels:
            model, calibrator, meta = load_model_bundle(models_dir, bucket, label_name)
            prob_col = f"p_{label_name.replace('label_', '')}"
            if calibrator is None or meta is None:
                if label_name != "label_21_big":
                    summary["missing_optional_rows"][label_name] += int(mask.sum())
                continue
            medians = meta.get("feature_medians", {})
            feature_names = meta["feature_names"]
            probabilities = calibrator.predict_proba(
                _fill_features(bucket_frame, feature_names, medians)
            )[:, 1]
            scored.loc[mask, prob_col] = probabilities
            scored.loc[mask, "model_run_id"] = meta.get("run_id")
    return scored, summary
