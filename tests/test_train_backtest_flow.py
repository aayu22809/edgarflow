from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from edgar_edge.backtest import engine as backtest_engine
from edgar_edge.config import Settings
from edgar_edge.io import read_parquet_meta, write_parquet
from edgar_edge.model import train as train_mod
from edgar_edge.model.train import load_run_manifest, score_frame, train_from_table
from edgar_edge.scan import daily as daily_mod


FEATURES = [
    "transaction_value",
    "shares",
    "price_per_share",
    "post_transaction_shares",
    "dist_from_52w_high",
    "dist_from_52w_low",
    "ret_21d",
    "ret_63d",
    "ret_252d",
    "vol_21d",
    "dollar_volume_20d_median",
    "market_cap",
    "market_cap_bucket_code",
    "n_prior_trades",
    "n_prior_buys_2y",
    "n_prior_sells_2y",
    "prior_buy_hit_rate_21d",
    "cluster_size_5d",
    "cluster_value_5d",
    "cluster_has_ceo_5d",
    "cluster_has_cfo_5d",
    "is_director",
    "is_officer",
    "is_ten_percent_owner",
]

LABELS = [
    "label_1_pos",
    "label_5_pos",
    "label_21_pos",
    "label_1_big",
    "label_5_big",
    "label_21_big",
]


def _synthetic_modeling_table(tmp_path: Path) -> Path:
    dates = pd.date_range("2018-01-01", periods=72, freq="MS")
    rows = []
    for idx, dt in enumerate(dates):
        entry_date = (dt + pd.Timedelta(days=1)).date()
        rows.append(
            {
                "row_id": f"row-{idx}",
                "ticker": "AAPL",
                "filed_at": dt.isoformat(),
                "transaction_date": dt.date().isoformat(),
                "as_of_dt": dt,
                "as_of_ts": dt.isoformat(),
                "entry_date": str(entry_date),
                "exit_date_1": str((pd.Timestamp(entry_date) + pd.Timedelta(days=1)).date()),
                "exit_date_5": str((pd.Timestamp(entry_date) + pd.Timedelta(days=5)).date()),
                "exit_date_21": str((pd.Timestamp(entry_date) + pd.Timedelta(days=21)).date()),
                "entry_open": 100.0 + idx,
                "exit_close_1": 101.0 + idx,
                "exit_close_5": 103.0 + idx,
                "exit_close_21": 110.0 + idx,
                "entry_dollar_volume": 2_000_000.0,
                "market_cap_bucket": "micro",
                "car_1": 0.01 if idx % 2 == 0 else -0.01,
                "car_5": 0.02 if idx % 2 == 0 else -0.02,
                "car_21": 0.06 if idx % 2 == 0 else -0.03,
                "ret_1": 0.01 if idx % 2 == 0 else -0.01,
                "ret_5": 0.02 if idx % 2 == 0 else -0.02,
                "ret_21": 0.06 if idx % 2 == 0 else -0.03,
                "label_1_pos": int(idx % 2 == 0),
                "label_5_pos": int(idx % 2 == 0),
                "label_21_pos": int(idx % 2 == 0),
                "label_1_big": 0,
                "label_5_big": int(idx % 4 == 0),
                "label_21_big": int(idx % 3 == 0),
            }
        )
    frame = pd.DataFrame(rows)
    for offset, feature in enumerate(FEATURES):
        if feature in frame.columns:
            continue
        frame[feature] = float(offset + 1)
    frame["market_cap"] = 300_000_000.0
    frame["market_cap_bucket_code"] = 0
    frame["dollar_volume_20d_median"] = 2_000_000.0
    frame["cluster_value_5d"] = [100_000.0 + idx for idx in range(len(frame))]
    frame["n_prior_buys_2y"] = [idx % 5 for idx in range(len(frame))]
    table_path = tmp_path / "modeling_table.parquet"
    write_parquet(
        frame,
        table_path,
        metadata={
            "feature_list": FEATURES,
            "label_list": LABELS,
            "source_date_range": ["2018-01-01", "2023-12-31"],
            "as_of_min": frame["as_of_dt"].min().isoformat(),
            "as_of_max": frame["as_of_dt"].max().isoformat(),
        },
    )
    return table_path


def test_train_writes_run_manifest_and_walkforward_artifacts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    table_path = _synthetic_modeling_table(tmp_path)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "n_estimators", 20)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "max_depth", 2)
    run_dir = train_from_table(table_path, "label_21_big", out_dir=tmp_path / "models")

    manifest = load_run_manifest(run_dir)
    assert manifest["expected_scan_labels"] == ["label_1_pos", "label_21_pos", "label_21_big"]
    assert Path(manifest["walkforward_artifacts"]["oof_predictions_parquet"]).exists()
    assert Path(manifest["walkforward_artifacts"]["folds_parquet"]).exists()
    assert Path(manifest["walkforward_artifacts"]["metrics_json"]).exists()
    bundle_meta = json.loads((run_dir / "micro_label_21_big" / "meta.json").read_text())
    assert "feature_medians" in bundle_meta
    assert bundle_meta["source_modeling_table"] == str(table_path)


def test_score_frame_uses_persisted_medians_and_marks_missing_primary(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    table_path = _synthetic_modeling_table(tmp_path)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "n_estimators", 20)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "max_depth", 2)
    run_dir = train_from_table(table_path, "label_21_big", out_dir=tmp_path / "models")

    frame = pd.read_parquet(table_path).iloc[:2].copy()
    frame.loc[frame.index[0], FEATURES[0]] = None
    frame.loc[frame.index[1], "market_cap_bucket"] = "small"
    scored, summary = score_frame(frame, run_dir, labels=["label_21_big", "label_21_pos", "label_1_pos"])

    assert scored.iloc[0]["p_21_big"] is not None
    assert scored.iloc[1]["scan_skip_reason"] == "missing_primary_model"
    assert summary["missing_primary_rows"] == 1


def test_backtest_reads_oof_artifacts_without_retraining(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    table_path = _synthetic_modeling_table(tmp_path)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "n_estimators", 20)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "max_depth", 2)
    run_dir = train_from_table(table_path, "label_21_big", out_dir=tmp_path / "models")

    def _boom(*args, **kwargs):
        raise AssertionError("backtest should not retrain")

    monkeypatch.setattr(train_mod, "train_calibrated_classifier", _boom)

    def _spy_history(*args, **kwargs):
        return pd.DataFrame(
            {
                "Date": pd.date_range("2022-01-01", periods=400, freq="D"),
                "Close": [100 + idx for idx in range(400)],
            }
        )

    monkeypatch.setattr(backtest_engine, "_fetch_spy_curve", _spy_history)
    settings = Settings(sec_user_agent="test-agent", report_dir=tmp_path / "reports")
    summary, report_dir, _ = backtest_engine.run_v1_backtest(
        run_dir,
        "2022-01-01",
        "2023-12-31",
        settings,
        out_dir=tmp_path / "bt",
    )

    assert "primary_21d" in summary
    assert "honesty_block" in summary
    assert (report_dir / "summary.json").exists()
    assert (report_dir / "trades.parquet").exists()
    assert (report_dir / "equity_curve.parquet").exists()
    assert (report_dir / "markdown_summary.md").exists()


def test_scan_scores_fresh_frame_and_writes_markdown(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    table_path = _synthetic_modeling_table(tmp_path)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "n_estimators", 20)
    monkeypatch.setitem(train_mod.DEFAULT_XGB_PARAMS, "max_depth", 2)
    run_dir = train_from_table(table_path, "label_21_big", out_dir=tmp_path / "models")
    latest_link = tmp_path / "models" / "latest"
    settings = Settings(sec_user_agent="test-agent", model_dir=tmp_path / "models", data_dir=tmp_path / "data")

    fresh_frame = pd.read_parquet(table_path).iloc[:1].copy()
    fresh_frame["entry_date"] = ["2024-01-15"]

    def _fresh_build(start, end, settings, ingest_options=None):
        return fresh_frame, {}, {}

    monkeypatch.setattr(daily_mod, "build_modeling_frame_for_window", _fresh_build)
    out_path = daily_mod.run_daily_scan("2024-01-15", 5, 0.0, tmp_path / "scan.json", settings)
    payload = json.loads(Path(out_path).read_text())

    assert latest_link.exists()
    assert len(payload["candidates"]) == 1
    assert Path(out_path).with_suffix(".md").exists()
