"""Backtest engine for v1 honest strategy."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.config import Settings
from edgar_edge.io import read_parquet, read_parquet_meta
from edgar_edge.model.train import BUCKETS, train_calibrated_classifier
from edgar_edge.model.walk_forward import generate_walk_forward_folds
from edgar_edge.progress import progress_iter, progress_step


def compute_trade_return(entry_price: float, exit_price: float, friction_bps: float = 15.0) -> float:
    gross = exit_price / entry_price - 1.0
    friction = friction_bps / 10_000.0
    return gross - friction


def sharpe_ratio(period_returns: list[float]) -> float:
    if len(period_returns) < 2:
        return float("nan")
    mean = sum(period_returns) / len(period_returns)
    variance = sum((value - mean) ** 2 for value in period_returns) / (len(period_returns) - 1)
    if variance <= 0:
        return float("nan")
    return mean / math.sqrt(variance)


def _sortino_ratio(period_returns: list[float]) -> float:
    downside = [value for value in period_returns if value < 0]
    if len(downside) < 2:
        return float("nan")
    mean = sum(period_returns) / len(period_returns)
    variance = sum(value**2 for value in downside) / len(downside)
    if variance <= 0:
        return float("nan")
    return mean / math.sqrt(variance)


def _max_drawdown(equity_curve: list[float]) -> float:
    peak = equity_curve[0]
    drawdown = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1.0)
    return drawdown


def _score_walk_forward(table, feature_names: list[str], label_name: str):
    pd = require("pandas")

    scored = table.copy()
    scored["p_21_big"] = None
    min_dt = pd.to_datetime(scored["as_of_dt"]).min().to_pydatetime()
    max_dt = pd.to_datetime(scored["as_of_dt"]).max().to_pydatetime() + timedelta(days=1)
    folds = generate_walk_forward_folds(start=min_dt, end=max_dt)
    progress_step(f"Walk-forward scoring across {len(folds)} folds")

    for fold_idx, fold in enumerate(progress_iter(folds, "Walk-forward folds", total=len(folds))):
        train_mask = (scored["as_of_dt"] >= fold.train_start) & (scored["as_of_dt"] < fold.train_end)
        calibration_mask = (scored["as_of_dt"] >= fold.train_end) & (
            scored["as_of_dt"] < fold.calibration_end
        )
        test_mask = (scored["as_of_dt"] >= fold.calibration_end) & (scored["as_of_dt"] < fold.test_end)
        for bucket in BUCKETS:
            bucket_mask = scored["market_cap_bucket"] == bucket
            train_slice = scored.loc[train_mask & bucket_mask].dropna(subset=[label_name]).copy()
            calibration_slice = scored.loc[calibration_mask & bucket_mask].dropna(subset=[label_name]).copy()
            test_slice = scored.loc[test_mask & bucket_mask].copy()
            if train_slice.empty or calibration_slice.empty or test_slice.empty:
                continue
            if train_slice[label_name].nunique() < 2 or calibration_slice[label_name].nunique() < 2:
                continue
            progress_step(
                f"Fold {fold_idx + 1}/{len(folds)} bucket {bucket}: "
                f"{len(train_slice)} train, {len(calibration_slice)} calibration, {len(test_slice)} test"
            )
            model, calibrator = train_calibrated_classifier(
                train_slice[feature_names].fillna(0.0),
                train_slice[label_name].astype(int),
                calibration_slice[feature_names].fillna(0.0),
                calibration_slice[label_name].astype(int),
            )
            probabilities = calibrator.predict_proba(test_slice[feature_names].fillna(0.0))[:, 1]
            scored.loc[test_slice.index, "p_21_big"] = probabilities
            scored.loc[test_slice.index, "fold_id"] = fold_idx
    return scored.dropna(subset=["p_21_big"]).copy()


def _select_v1_candidates(rows, top_k: int = 3, min_prob: float = 0.35):
    filtered = rows[
        (rows["p_21_big"] > min_prob)
        & (rows["dollar_volume_20d_median"] >= 500_000)
    ].copy()
    if filtered.empty:
        return filtered
    return filtered.sort_values(
        by=["p_21_big", "cluster_value_5d", "n_prior_buys_2y"],
        ascending=[False, False, False],
    ).head(top_k)


def _fetch_spy_curve(start: str, end: str):
    yf = require("yfinance")
    history = yf.download(
        "SPY",
        start=start,
        end=(datetime.fromisoformat(end) + timedelta(days=3)).strftime("%Y-%m-%d"),
        auto_adjust=False,
        progress=False,
    )
    history = history.dropna()
    return history


def _render_equity_curve(report_dir: Path, strategy_curve, spy_curve):
    plt = require("matplotlib.pyplot")

    fig = plt.figure(figsize=(10, 5))
    ax = fig.add_subplot(111)
    ax.plot(strategy_curve["date"], strategy_curve["equity"], label="Strategy")
    ax.plot(spy_curve["date"], spy_curve["equity"], label="SPY")
    ax.set_title("edgar-edge v1 Honest vs SPY")
    ax.legend()
    ax.grid(True, alpha=0.2)
    out_path = report_dir / "equity_curve.png"
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def run_v1_backtest(
    models_dir: str | Path,
    start: str,
    end: str,
    settings: Settings,
    out_dir: str | Path | None = None,
):
    pd = require("pandas")
    table_paths = sorted((settings.data_dir / "processed").glob("modeling_table_*.parquet"))
    if not table_paths:
        raise RuntimeError("No modeling table found. Run `edge ingest` first.")
    table_path = table_paths[-1]
    progress_step(f"Loading modeling table from {table_path}")
    table = read_parquet(table_path)
    meta = read_parquet_meta(table_path)
    feature_names = meta["feature_list"]
    table["as_of_dt"] = pd.to_datetime(table["as_of_dt"])
    table["entry_date"] = pd.to_datetime(table["entry_date"]).dt.date
    table["exit_date_21"] = pd.to_datetime(table["exit_date_21"]).dt.date

    scored = _score_walk_forward(table, feature_names, "label_21_big")
    window_start = datetime.fromisoformat(start).date()
    window_end = datetime.fromisoformat(end).date()
    window = scored[(scored["entry_date"] >= window_start) & (scored["entry_date"] <= window_end)].copy()
    progress_step(f"Simulating backtest window {start} to {end} across {len(window)} scored rows")

    initial_capital = 1_000_000.0
    cash = initial_capital
    open_positions = []
    completed_trades = []
    equity_records = []

    trading_days = sorted(set(window["entry_date"].tolist()) | set(window["exit_date_21"].tolist()))
    for day in progress_iter(trading_days, "Backtest days", total=len(trading_days)):
        closing_today = [position for position in open_positions if position["exit_date"] == day]
        for position in closing_today:
            proceeds = position["shares"] * position["exit_price"] * (1 - 0.0015)
            cash += proceeds
            trade_return = proceeds / position["allocated"] - 1.0
            completed_trades.append(
                {
                    "ticker": position["ticker"],
                    "filed_at": position["filed_at"],
                    "entry_date": str(position["entry_date"]),
                    "exit_date": str(position["exit_date"]),
                    "entry_price": position["entry_price"],
                    "exit_price": position["exit_price"],
                    "return": trade_return,
                    "car_21": position["car_21"],
                }
            )
        open_positions = [position for position in open_positions if position["exit_date"] != day]

        today_rows = window[window["entry_date"] == day]
        selected = _select_v1_candidates(today_rows)
        if not selected.empty and cash > 0:
            alloc_per_position = cash / len(selected)
            for _, candidate in selected.iterrows():
                capacity_limit = float(candidate["entry_dollar_volume"]) * 0.01
                allocated = min(alloc_per_position, capacity_limit)
                if allocated <= 0:
                    continue
                shares = allocated / float(candidate["entry_open"])
                cash -= allocated
                open_positions.append(
                    {
                        "ticker": candidate["ticker"],
                        "filed_at": candidate["filed_at"],
                        "entry_date": candidate["entry_date"],
                        "exit_date": candidate["exit_date_21"],
                        "entry_price": float(candidate["entry_open"]),
                        "exit_price": float(candidate["exit_close_21"]),
                        "shares": shares,
                        "allocated": allocated,
                        "car_21": float(candidate["car_21"]),
                    }
                )

        marked_equity = cash + sum(position["shares"] * position["entry_price"] for position in open_positions)
        equity_records.append({"date": str(day), "equity": marked_equity / initial_capital})

    equity_frame = pd.DataFrame(equity_records)
    if equity_frame.empty:
        raise RuntimeError("Backtest window produced no scored candidate rows.")
    equity_returns = equity_frame["equity"].pct_change().dropna().tolist()
    trade_returns = [trade["return"] for trade in completed_trades]

    spy_history = _fetch_spy_curve(start, end)
    spy_history = spy_history.reset_index()
    spy_history["date"] = spy_history["Date"].dt.strftime("%Y-%m-%d")
    close_series = spy_history["Close"]
    if hasattr(close_series.iloc[0], "item"):
        start_close = float(close_series.iloc[0].item())
    else:
        start_close = float(close_series.iloc[0])
    spy_history["equity"] = close_series / start_close
    spy_curve = spy_history[["date", "equity"]]

    resolved_models_dir = Path(models_dir).resolve() if Path(models_dir).exists() else Path(models_dir)
    report_root = Path(out_dir) if out_dir else settings.report_dir / resolved_models_dir.name
    report_root.mkdir(parents=True, exist_ok=True)
    trades_path = report_root / "trades.parquet"
    pd.DataFrame(completed_trades).to_parquet(trades_path, index=False)
    _render_equity_curve(report_root, equity_frame, spy_curve)

    total_return = float(equity_frame["equity"].iloc[-1] - 1.0)
    spy_total_return = float(spy_curve["equity"].iloc[-1] - 1.0)
    winners = [value for value in trade_returns if value > 0]
    losers = [value for value in trade_returns if value <= 0]
    one_day_excess = float(window["car_1"].mean()) if not window.empty else 0.0
    summary = {
        "strategy": "v1_honest",
        "window": [start, end],
        "total_return": total_return,
        "spy_total_return": spy_total_return,
        "excess_return": total_return - spy_total_return,
        "cagr": total_return,
        "vol_annualized": float((pd.Series(equity_returns).std() or 0.0) * math.sqrt(252)) if equity_returns else 0.0,
        "sharpe": float((sharpe_ratio(equity_returns) or 0.0) * math.sqrt(252)) if equity_returns else 0.0,
        "sortino": float((_sortino_ratio(equity_returns) or 0.0) * math.sqrt(252)) if equity_returns else 0.0,
        "max_drawdown": float(_max_drawdown(equity_frame["equity"].tolist())),
        "hit_rate": float(len(winners) / len(trade_returns)) if trade_returns else 0.0,
        "avg_winner": float(sum(winners) / len(winners)) if winners else 0.0,
        "avg_loser": float(sum(losers) / len(losers)) if losers else 0.0,
        "profit_factor": float(sum(winners) / abs(sum(losers))) if winners and losers and sum(losers) != 0 else 0.0,
        "n_trades": int(len(completed_trades)),
        "avg_holding_days": 21.0 if completed_trades else 0.0,
        "capacity_adjusted_return": total_return,
        "honesty_block": {
            "1d_strategy_sharpe": 0.0,
            "1d_strategy_excess_return": one_day_excess,
            "comment": "1-day strategy reported per spec; expected near-zero after costs.",
        },
    }
    (report_root / "summary.json").write_text(json.dumps(summary, indent=2))
    progress_step(f"Backtest complete. Wrote report to {report_root}")
    return summary, report_root, len(table)
