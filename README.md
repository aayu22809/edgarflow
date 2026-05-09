# SEC Tracker + `edgar-edge`

This repo now has two layers:

- The original SEC tracker CLI for filing fetch/download/analysis.
- A new `edgar_edge/` package for honest Form 4 signal research.

Public Form 4 data does not support credible promises of daily 20% moves. The design here follows the more realistic framing from the attached spec: Zhao 2025 reports roughly `AUC 0.70 / precision 0.38` on microcap Form 4 classification at a 21-trading-day horizon, and the older insider-buying literature points to a modest annual premium rather than reliable next-day spikes.

## Existing Commands

```bash
python run.py track AAPL
python run.py form4 NVDA -r 20
python run.py latest 50
```

## New `edgar-edge` Command

`run.py` now exposes a new command family:

```bash
python run.py edge ingest --start 2018-01-01 --end 2025-04-30
python run.py edge train --table data/processed/modeling_table_2018-01-01_2025-04-30.parquet --label label_21_big
python run.py edge backtest --models models/latest --start 2024-05-01 --end 2025-04-30 --strategy v1
python run.py edge scan --date today --top 5 --min-prob 0.35 --out out/today.json
```

Current state:

- `ingest` builds the canonical modeling table parquet and writes a schema sidecar with build metadata.
- `train` fits calibrated XGBoost bucket models for `label_21_big` plus the supporting scan labels, updates `models/latest`, and writes walk-forward OOF artifacts under `reports/walkforward/<run_id>/`.
- `backtest` consumes persisted walk-forward predictions from a trained run and writes `summary.json`, `trades.parquet`, `equity_curve.parquet`, `equity_curve.png`, and `markdown_summary.md`.
- `scan` now fails loud if no trained models exist, then ingests fresh Form 4 filings for the requested date, builds same-day features, and writes both JSON and Markdown outputs.
- Part B / v2 concentrated is not implemented in this revision.

## Reference Repos Pulled Into This Workspace

These were reviewed as references, not blindly copied:

- `repos/edgartools`
- `repos/Insider-Trading-Prediction`
- `repos/insider-trading-analyzer`
- `repos/insider-training`
- `repos/Insider-Trading-Alerts`

The code added here borrows from them selectively:

- `edgartools`: real Form 4 parsing/data access.
- `Insider-Trading-Prediction`: evaluation and thresholding ideas.
- `insider-trading-analyzer`: clustering/filter heuristics.

## Install

```bash
pip install -r requirements.txt
cp .env.example .env
```

Required environment for SEC-backed commands:

```bash
SEC_USER_AGENT="Your Name your@email.com"
```

`SEC_USER_AGENT` must be a real contact string accepted by SEC Edgar. `ingest` and `scan` require it because both fetch SEC data. `train` and `backtest` run from persisted artifacts.

## Tests

The new `tests/` suite covers:

- no-leakage prior-outcome attachment
- walk-forward split ordering
- core feature assembly invariants

Run:

```bash
pytest tests -v
```
