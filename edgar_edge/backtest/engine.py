"""Backtest engine for v1 honest strategy."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.config import Settings
from edgar_edge.io import read_parquet
from edgar_edge.model.train import load_run_manifest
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


def _annualized_cagr(total_return: float, start: str, end: str) -> float:
    start_dt = datetime.fromisoformat(start).date()
    end_dt = datetime.fromisoformat(end).date()
    years = max((end_dt - start_dt).days / 365.25, 1 / 365.25)
    return float((1.0 + total_return) ** (1.0 / years) - 1.0)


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


def _render_equity_curve(report_dir: Path, strategy_curve, spy_curve, name: str):
    plt = require("matplotlib.pyplot")

    fig = plt.figure(figsize=(10, 5))
    ax = fig.add_subplot(111)
    ax.plot(strategy_curve["date"], strategy_curve["equity"], label="Strategy")
    ax.plot(spy_curve["date"], spy_curve["equity"], label="SPY")
    ax.set_title(name)
    ax.legend()
    ax.grid(True, alpha=0.2)
    out_path = report_dir / "equity_curve.png"
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def _select_candidates(rows, score_col: str, top_k: int = 3, min_prob: float = 0.35):
    filtered = rows[
        (rows[score_col] > min_prob)
        & (rows["dollar_volume_20d_median"] >= 500_000)
        & rows["scan_skip_reason"].isna()
    ].copy()
    if filtered.empty:
        return filtered
    return filtered.sort_values(
        by=[score_col, "cluster_value_5d", "n_prior_buys_2y"],
        ascending=[False, False, False],
    ).head(top_k)


def _simulate_strategy(window, score_col: str, exit_date_col: str, exit_price_col: str):
    pd = require("pandas")

    initial_capital = 1_000_000.0
    cash = initial_capital
    open_positions = []
    completed_trades = []
    equity_records = []

    trading_days = sorted(set(window["entry_date"].tolist()) | set(window[exit_date_col].tolist()))
    for day in progress_iter(trading_days, f"Backtest {score_col}", total=len(trading_days)):
        closing_today = [position for position in open_positions if position["exit_date"] == day]
        for position in closing_today:
            trade_return = compute_trade_return(position["entry_price"], position["exit_price"])
            proceeds = position["allocated"] * (1.0 + trade_return)
            cash += proceeds
            completed_trades.append(
                {
                    "ticker": position["ticker"],
                    "filed_at": position["filed_at"],
                    "entry_date": str(position["entry_date"]),
                    "exit_date": str(position["exit_date"]),
                    "entry_price": position["entry_price"],
                    "exit_price": position["exit_price"],
                    "return": trade_return,
                    "score_col": score_col,
                    "score": position["score"],
                    "car": position["car"],
                }
            )
        open_positions = [position for position in open_positions if position["exit_date"] != day]

        today_rows = window[window["entry_date"] == day]
        selected = _select_candidates(today_rows, score_col)
        if not selected.empty and cash > 0:
            alloc_per_position = cash / len(selected)
            for _, candidate in selected.iterrows():
                capacity_limit = float(candidate["entry_dollar_volume"]) * 0.01
                allocated = min(alloc_per_position, capacity_limit)
                if allocated <= 0:
                    continue
                cash -= allocated
                open_positions.append(
                    {
                        "ticker": candidate["ticker"],
                        "filed_at": candidate["filed_at"],
                        "entry_date": candidate["entry_date"],
                        "exit_date": candidate[exit_date_col],
                        "entry_price": float(candidate["entry_open"]),
                        "exit_price": float(candidate[exit_price_col]),
                        "allocated": allocated,
                        "score": float(candidate[score_col]),
                        "car": float(candidate["car_21"] if exit_date_col == "exit_date_21" else candidate["car_1"]),
                    }
                )

        marked_equity = cash + sum(position["allocated"] for position in open_positions)
        equity_records.append({"date": str(day), "equity": marked_equity / initial_capital})

    equity_frame = pd.DataFrame(equity_records)
    trades_frame = pd.DataFrame(completed_trades)
    return equity_frame, trades_frame


def _strategy_summary(equity_frame, trades_frame, start: str, end: str):
    pd = require("pandas")

    equity_returns = equity_frame["equity"].pct_change().dropna().tolist() if not equity_frame.empty else []
    trade_returns = trades_frame["return"].tolist() if not trades_frame.empty else []
    total_return = float(equity_frame["equity"].iloc[-1] - 1.0) if not equity_frame.empty else 0.0
    winners = [value for value in trade_returns if value > 0]
    losers = [value for value in trade_returns if value <= 0]
    return {
        "total_return": total_return,
        "cagr": _annualized_cagr(total_return, start, end),
        "vol_annualized": float((pd.Series(equity_returns).std() or 0.0) * math.sqrt(252)) if equity_returns else 0.0,
        "sharpe": float((sharpe_ratio(equity_returns) or 0.0) * math.sqrt(252)) if equity_returns else 0.0,
        "sortino": float((_sortino_ratio(equity_returns) or 0.0) * math.sqrt(252)) if equity_returns else 0.0,
        "max_drawdown": float(_max_drawdown(equity_frame["equity"].tolist())) if not equity_frame.empty else 0.0,
        "hit_rate": float(len(winners) / len(trade_returns)) if trade_returns else 0.0,
        "avg_winner": float(sum(winners) / len(winners)) if winners else 0.0,
        "avg_loser": float(sum(losers) / len(losers)) if losers else 0.0,
        "profit_factor": float(sum(winners) / abs(sum(losers))) if winners and losers and sum(losers) != 0 else 0.0,
        "n_trades": int(len(trade_returns)),
    }


def _markdown_summary(summary: dict) -> str:
    primary = summary["primary_21d"]
    honesty = summary["honesty_block"]
    return "\n".join(
        [
            "# edgar-edge v1 backtest",
            "",
            f"- Window: {summary['window'][0]} to {summary['window'][1]}",
            f"- 21d total return: {primary['total_return']:.4f}",
            f"- 21d CAGR: {primary['cagr']:.4f}",
            f"- 21d Sharpe: {primary['sharpe']:.4f}",
            f"- 21d Max DD: {primary['max_drawdown']:.4f}",
            f"- 1d total return: {honesty['total_return']:.4f}",
            f"- 1d Sharpe: {honesty['sharpe']:.4f}",
            "",
            "No daily 20% promises. This report is a strategy-level evaluation only.",
        ]
    )


def _resolve_model_run_dir(models_dir: str | Path) -> Path:
    model_path = Path(models_dir)
    if not model_path.exists():
        raise RuntimeError(f"Model run directory not found: {models_dir}")
    return model_path.resolve() if model_path.is_symlink() else model_path


def run_v1_backtest(
    models_dir: str | Path,
    start: str,
    end: str,
    settings: Settings,
    out_dir: str | Path | None = None,
):
    pd = require("pandas")

    model_run_dir = _resolve_model_run_dir(models_dir)
    manifest = load_run_manifest(model_run_dir)
    oof_path = manifest["walkforward_artifacts"]["oof_predictions_parquet"]
    progress_step(f"Loading walk-forward predictions from {oof_path}")
    table = read_parquet(oof_path)
    table["entry_date"] = pd.to_datetime(table["entry_date"]).dt.date
    table["exit_date_1"] = pd.to_datetime(table["exit_date_1"]).dt.date
    table["exit_date_21"] = pd.to_datetime(table["exit_date_21"]).dt.date
    table["scan_skip_reason"] = table.get("scan_skip_reason")

    window_start = datetime.fromisoformat(start).date()
    window_end = datetime.fromisoformat(end).date()
    window = table[(table["entry_date"] >= window_start) & (table["entry_date"] <= window_end)].copy()
    if window.empty:
        raise RuntimeError("Backtest window produced no scored candidate rows.")

    progress_step(f"Simulating backtest window {start} to {end} across {len(window)} scored rows")
    equity_21, trades_21 = _simulate_strategy(window, "p_21_big", "exit_date_21", "exit_close_21")
    equity_1, trades_1 = _simulate_strategy(window, "p_1_pos", "exit_date_1", "exit_close_1")

    spy_history = _fetch_spy_curve(start, end)
    spy_history = spy_history.reset_index()
    spy_history["date"] = spy_history["Date"].dt.strftime("%Y-%m-%d")
    close_series = spy_history["Close"]
    start_close = float(close_series.iloc[0].item() if hasattr(close_series.iloc[0], "item") else close_series.iloc[0])
    spy_history["equity"] = close_series / start_close
    spy_curve = spy_history[["date", "equity"]]

    run_id = manifest["run_id"]
    report_root = Path(out_dir) if out_dir else settings.report_dir / "backtest" / run_id
    report_root.mkdir(parents=True, exist_ok=True)
    trades_path = report_root / "trades.parquet"
    equity_path = report_root / "equity_curve.parquet"
    trades_21.to_parquet(trades_path, index=False)
    equity_21.to_parquet(equity_path, index=False)
    _render_equity_curve(report_root, equity_21, spy_curve, "edgar-edge v1 Honest vs SPY")

    primary_summary = _strategy_summary(equity_21, trades_21, start, end)
    honesty_summary = _strategy_summary(equity_1, trades_1, start, end)
    spy_total_return = float(spy_curve["equity"].iloc[-1] - 1.0)
    summary = {
        "strategy": "v1_honest",
        "run_id": run_id,
        "window": [start, end],
        "spy_total_return": spy_total_return,
        "primary_21d": {
            **primary_summary,
            "excess_return": primary_summary["total_return"] - spy_total_return,
        },
        "honesty_block": {
            **honesty_summary,
            "excess_return": honesty_summary["total_return"] - spy_total_return,
            "comment": "1-day strategy reported per spec; expected near-zero after costs.",
        },
    }
    (report_root / "summary.json").write_text(json.dumps(summary, indent=2))
    (report_root / "markdown_summary.md").write_text(_markdown_summary(summary))
    progress_step(f"Backtest complete. Wrote report to {report_root}")
    return summary, report_root, len(table)
