"""Build the canonical modeling table."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from edgar_edge._deps import require
from edgar_edge.config import Settings
from edgar_edge.features.insider import attach_prior_outcomes, build_history_snapshot
from edgar_edge.features.market import (
    dist_from_52w_high,
    dist_from_52w_low,
    market_cap_bucket,
    realized_volatility,
    trailing_return,
)
from edgar_edge.ingest.bulk_ingest import IngestOptions
from edgar_edge.ingest.edgar_form4 import fetch_form4_transactions_with_summary, filter_modeling_rows
from edgar_edge.io import write_parquet
from edgar_edge.model.label import compute_forward_label, next_regular_session_open
from edgar_edge.progress import progress_iter, progress_step


FEATURE_COLUMNS = [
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

LABEL_COLUMNS = [
    "label_1_pos",
    "label_5_pos",
    "label_21_pos",
    "label_1_big",
    "label_5_big",
    "label_21_big",
    "ret_1",
    "ret_5",
    "ret_21",
    "car_1",
    "car_5",
    "car_21",
]

MARKET_CAP_BUCKET_CODE = {"micro": 0, "small": 1, "mid": 2, "large": 3}


def _to_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)


def _safe_role_flag(title: str | None, keywords: tuple[str, ...]) -> bool:
    value = str(title or "").lower()
    return any(keyword in value for keyword in keywords)


def _normalize_trade_rows(rows: list[dict]) -> list[dict]:
    normalized = []
    for idx, row in enumerate(rows):
        filed_at = _to_datetime(row["filed_at"])
        transaction_date = _to_datetime(row["transaction_date"])
        title = row.get("officer_title")
        normalized.append(
            {
                **row,
                "row_id": row.get("row_id") or f"{row['accession_no']}:{idx}",
                "filed_at_dt": filed_at,
                "transaction_date_dt": transaction_date,
                "as_of_dt": filed_at,
                "as_of_ts": filed_at.isoformat(),
                "entry_date": next_regular_session_open(filed_at),
                "insider_key": row.get("cik_reporter") or row.get("reporter_name") or row["accession_no"],
                "cluster_is_ceo": _safe_role_flag(title, ("chief executive", "ceo")),
                "cluster_is_cfo": _safe_role_flag(title, ("chief financial", "cfo")),
            }
        )
    normalized.sort(key=lambda item: item["as_of_dt"])
    return normalized


def _load_market_cap_cache(cache_path: Path) -> dict[str, float]:
    if not cache_path.exists():
        return {}
    return json.loads(cache_path.read_text())


def _save_market_cap_cache(cache_path: Path, payload: dict[str, float]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(payload, indent=2, sort_keys=True))


def _fetch_market_caps(tickers: list[str], settings: Settings) -> dict[str, float]:
    yf = require("yfinance")
    cache_path = settings.data_dir / "cache" / "market_caps.json"
    cache = _load_market_cap_cache(cache_path)
    dirty = False
    uncached = [ticker for ticker in sorted(set(tickers)) if ticker not in cache]
    if uncached:
        progress_step(f"Fetching market caps for {len(uncached)} uncached tickers")
    for ticker in progress_iter(uncached, "Market caps", total=len(uncached)) if uncached else []:
        if ticker in cache:
            continue
        try:
            fast_info = dict(getattr(yf.Ticker(ticker), "fast_info", {}) or {})
            market_cap = fast_info.get("market_cap")
            if market_cap is None:
                info = getattr(yf.Ticker(ticker), "info", {}) or {}
                market_cap = info.get("marketCap")
            if market_cap is not None:
                cache[ticker] = float(market_cap)
                dirty = True
        except Exception:
            continue
    if dirty:
        _save_market_cap_cache(cache_path, cache)
    return cache


def _download_price_history(tickers: list[str], start: datetime, end: datetime):
    yf = require("yfinance")

    histories: dict[str, object] = {}
    batch_size = 50
    start_str = (start - timedelta(days=400)).strftime("%Y-%m-%d")
    end_str = (end + timedelta(days=60)).strftime("%Y-%m-%d")
    batches = list(range(0, len(tickers), batch_size))
    progress_step(f"Downloading price history for {len(tickers)} tickers in {len(batches)} batches")
    for idx in progress_iter(batches, "Price history batches", total=len(batches)):
        batch = tickers[idx : idx + batch_size]
        data = yf.download(
            tickers=batch,
            start=start_str,
            end=end_str,
            auto_adjust=False,
            progress=False,
            threads=True,
            group_by="ticker",
        )
        if len(batch) == 1:
            ticker = batch[0]
            frame = data.copy()
            frame.columns = [str(col) for col in frame.columns]
            histories[ticker] = frame.dropna(how="all")
            continue
        for ticker in batch:
            if ticker not in data:
                continue
            frame = data[ticker].copy()
            frame.columns = [str(col) for col in frame.columns]
            histories[ticker] = frame.dropna(how="all")
    return histories


def _frame_slice_before_entry(frame, entry_date):
    return frame.loc[frame.index.date < entry_date]


def _lookup_entry_and_exit(frame, entry_date, horizon: int):
    index_dates = list(frame.index.date)
    if entry_date not in index_dates:
        return None, None
    entry_idx = index_dates.index(entry_date)
    exit_idx = entry_idx + horizon - 1
    if exit_idx >= len(frame):
        return None, None
    entry_open = float(frame.iloc[entry_idx]["Open"])
    exit_close = float(frame.iloc[exit_idx]["Close"])
    exit_date = index_dates[exit_idx]
    return (entry_open, exit_close), exit_date


def _cluster_features(trades_for_ticker: list[dict], trade: dict) -> dict:
    anchor = trade["transaction_date_dt"]
    start = anchor - timedelta(days=5)
    cluster = [
        item
        for item in trades_for_ticker
        if start <= item["transaction_date_dt"] <= anchor and item["transaction_code"] == "P"
    ]
    insiders = {item["insider_key"] for item in cluster}
    return {
        "cluster_size_5d": len(insiders),
        "cluster_value_5d": float(sum(float(item.get("transaction_value") or 0.0) for item in cluster)),
        "cluster_has_ceo_5d": any(bool(item.get("cluster_is_ceo")) for item in cluster),
        "cluster_has_cfo_5d": any(bool(item.get("cluster_is_cfo")) for item in cluster),
    }


def _build_modeling_frame(rows: list[dict], price_history_by_ticker, market_caps: dict[str, float]):
    pd = require("pandas")

    ticker_groups: dict[str, list[dict]] = {}
    for row in rows:
        ticker_groups.setdefault(row["ticker"], []).append(row)

    modeling_rows = []
    progress_step(f"Building modeling rows for {len(rows)} candidate transactions")
    for row in progress_iter(rows, "Modeling rows", total=len(rows)):
        ticker = row["ticker"]
        price_frame = price_history_by_ticker.get(ticker)
        spy_frame = price_history_by_ticker.get("SPY")
        if price_frame is None or spy_frame is None or price_frame.empty or spy_frame.empty:
            continue

        pre_entry = _frame_slice_before_entry(price_frame, row["entry_date"])
        if len(pre_entry) < 30:
            continue
        spy_pre_entry = _frame_slice_before_entry(spy_frame, row["entry_date"])
        if len(spy_pre_entry) < 30:
            continue

        price_label_data = {}
        for horizon in (1, 5, 21):
            stock_px, exit_date = _lookup_entry_and_exit(price_frame, row["entry_date"], horizon)
            spy_px, _ = _lookup_entry_and_exit(spy_frame, row["entry_date"], horizon)
            if stock_px is None or spy_px is None:
                price_label_data = {}
                break
            label = compute_forward_label(stock_px[0], stock_px[1], spy_px[0], spy_px[1])
            price_label_data[horizon] = (asdict(label), exit_date)
        if not price_label_data:
            continue

        history = build_history_snapshot(rows, row["as_of_ts"]).get(row["insider_key"], {})
        cluster = _cluster_features(ticker_groups[ticker], row)
        dollar_volume_20d_median = float((pre_entry["Close"] * pre_entry["Volume"]).tail(20).median())
        market_cap = market_caps.get(ticker)
        bucket = market_cap_bucket(market_cap)

        feature_row = {
            **row,
            **cluster,
            "entry_open": _lookup_entry_and_exit(price_frame, row["entry_date"], 1)[0][0],
            "exit_close_1": _lookup_entry_and_exit(price_frame, row["entry_date"], 1)[0][1],
            "exit_date_1": price_label_data[1][1].isoformat(),
            "exit_close_5": _lookup_entry_and_exit(price_frame, row["entry_date"], 5)[0][1],
            "exit_date_5": price_label_data[5][1].isoformat(),
            "exit_close_21": _lookup_entry_and_exit(price_frame, row["entry_date"], 21)[0][1],
            "exit_date_21": price_label_data[21][1].isoformat(),
            "entry_dollar_volume": float(
                (price_frame.loc[price_frame.index.date == row["entry_date"], "Close"]
                * price_frame.loc[price_frame.index.date == row["entry_date"], "Volume"]).iloc[0]
            ),
            "dist_from_52w_high": dist_from_52w_high(pre_entry["Close"].tolist()),
            "dist_from_52w_low": dist_from_52w_low(pre_entry["Close"].tolist()),
            "ret_21d": trailing_return(pre_entry["Close"].tolist(), 21),
            "ret_63d": trailing_return(pre_entry["Close"].tolist(), 63),
            "ret_252d": trailing_return(pre_entry["Close"].tolist(), 252),
            "vol_21d": realized_volatility(pre_entry["Close"].tolist(), 21),
            "dollar_volume_20d_median": dollar_volume_20d_median,
            "market_cap": market_cap,
            "market_cap_bucket": bucket,
            "market_cap_bucket_code": MARKET_CAP_BUCKET_CODE.get(bucket, -1),
            "n_prior_buys_2y": history.get("n_prior_buys_2y", 0),
            "n_prior_sells_2y": history.get("n_prior_sells_2y", 0),
            "prior_buy_hit_rate_21d": None,
            "n_prior_trades": 0,
        }
        for horizon in (1, 5, 21):
            label, _ = price_label_data[horizon]
            feature_row[f"ret_{horizon}"] = label["ret"]
            feature_row[f"car_{horizon}"] = label["car"]
            feature_row[f"label_{horizon}_pos"] = label["label_pos"]
            feature_row[f"label_{horizon}_big"] = label["label_big"]
        modeling_rows.append(feature_row)
    frame = pd.DataFrame(modeling_rows)
    if frame.empty:
        return frame
    enriched = attach_prior_outcomes(frame.to_dict("records"), "label_21_pos")
    frame = pd.DataFrame(enriched)
    frame["prior_buy_hit_rate_21d"] = frame["prior_win_rate"]
    frame["filed_at"] = frame["filed_at_dt"].dt.strftime("%Y-%m-%dT%H:%M:%S")
    frame["transaction_date"] = frame["transaction_date_dt"].dt.strftime("%Y-%m-%d")
    frame["entry_date"] = frame["entry_date"].astype(str)
    return frame


def build_modeling_frame_from_raw_rows(
    rows: list[dict],
    start: str,
    end: str,
    settings: Settings,
) -> tuple[object, dict]:
    pd = require("pandas")

    modeling_candidates = _normalize_trade_rows(filter_modeling_rows(rows, settings))
    if not modeling_candidates:
        return pd.DataFrame(), {
            "feature_list": FEATURE_COLUMNS,
            "label_list": LABEL_COLUMNS,
            "modeling_candidates": 0,
        }

    tickers = sorted({row["ticker"] for row in modeling_candidates if row.get("ticker")})
    price_history_by_ticker = _download_price_history(["SPY", *tickers], _to_datetime(start), _to_datetime(end))
    market_caps = _fetch_market_caps(tickers, settings)
    frame = _build_modeling_frame(modeling_candidates, price_history_by_ticker, market_caps)
    metadata = {
        "feature_list": FEATURE_COLUMNS,
        "label_list": LABEL_COLUMNS,
        "modeling_candidates": len(modeling_candidates),
        "source_date_range": [start, end],
    }
    if not frame.empty:
        frame["as_of_dt"] = pd.to_datetime(frame["as_of_dt"])
        metadata["as_of_min"] = frame["as_of_dt"].min().isoformat()
        metadata["as_of_max"] = frame["as_of_dt"].max().isoformat()
    return frame, metadata


def build_modeling_frame_for_window(
    start: str,
    end: str,
    settings: Settings,
    ingest_options: IngestOptions | None = None,
):
    progress_step("Starting ingest pipeline")
    raw_rows, ingest_summary = fetch_form4_transactions_with_summary(start, end, settings, ingest_options)
    progress_step("Filtering to qualifying modeling candidates")
    frame, metadata = build_modeling_frame_from_raw_rows(raw_rows, start, end, settings)
    metadata.update(
        {
            "ingest_manifest": ingest_summary.get("manifest_path"),
            "ingest_workers": ingest_summary.get("workers"),
            "ingest_skipped_filings": ingest_summary.get("filings_skipped"),
            "ingest_cache_hits": ingest_summary.get("cache_hits"),
            "ingest_cache_misses": ingest_summary.get("cache_misses"),
            "ingest_raw_rows": ingest_summary.get("raw_transaction_rows"),
        }
    )
    return frame, metadata, ingest_summary


def build_and_persist_modeling_table(
    start: str,
    end: str,
    settings: Settings,
    out_dir: str | Path | None = None,
    ingest_options: IngestOptions | None = None,
):
    frame, metadata, _ = build_modeling_frame_for_window(start, end, settings, ingest_options)
    if frame.empty:
        raise RuntimeError("No qualifying modeling candidates found for the requested window.")
    out_base = Path(out_dir) if out_dir else settings.data_dir / "processed"
    out_path = out_base / f"modeling_table_{start}_{end}.parquet"
    progress_step(f"Writing modeling table to {out_path}")
    write_parquet(
        frame,
        out_path,
        schema_version="v1",
        metadata=metadata,
    )
    progress_step(f"Ingest complete with {len(frame)} modeling rows")
    return out_path, len(frame)
