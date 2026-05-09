"""CLI entrypoint for the edgar-edge workflow."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edgar_edge.config import Settings, load_repo_dotenv
from edgar_edge.ingest.bulk_ingest import IngestOptions
from edgar_edge.ingest.persist import build_and_persist_modeling_table
from edgar_edge.backtest.engine import run_v1_backtest
from edgar_edge.model.train import train_from_table
from edgar_edge.scan.daily import run_daily_scan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="edgar-edge", description="Form 4 signal scanner")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", help="Fetch Form 4 filings")
    ingest_parser.add_argument("--start", required=True)
    ingest_parser.add_argument("--end", required=True)
    ingest_parser.add_argument("--out", default="data/processed")
    ingest_parser.add_argument(
        "--workers",
        type=int,
        default=8,
        help="Concurrent filing workers (default 8 — SEC Archive often returns 429 if too high)",
    )
    ingest_parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    ingest_parser.add_argument("--manifest", default=None, help="SQLite manifest path (default: data/cache/ingest/manifest.sqlite)")
    ingest_parser.add_argument(
        "--xml-cache-dir",
        default=None,
        help="Directory for cached ownership.xml (default: data/cache/form4_xml)",
    )
    ingest_parser.add_argument(
        "--window",
        choices=("monthly", "quarterly"),
        default="monthly",
        help="Discovery window split",
    )
    ingest_parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="Extra download attempts after the first failure (default: 2)",
    )

    scan_parser = subparsers.add_parser("scan", help="Score the latest daily candidate set")
    scan_parser.add_argument("--date", default="today")
    scan_parser.add_argument("--top", type=int, default=5)
    scan_parser.add_argument("--min-prob", type=float, default=0.35)
    scan_parser.add_argument("--out", default="out/today.json")

    train_parser = subparsers.add_parser("train", help="Train calibrated bucket models")
    train_parser.add_argument("--table", default="data/processed/modeling_table_*.parquet")
    train_parser.add_argument("--label", default="label_21_big")
    train_parser.add_argument("--out", default="models")

    backtest_parser = subparsers.add_parser("backtest", help="Run v1 honest backtest")
    backtest_parser.add_argument("--models", default="models/latest")
    backtest_parser.add_argument("--start", required=True)
    backtest_parser.add_argument("--end", required=True)
    backtest_parser.add_argument("--strategy", default="v1")
    backtest_parser.add_argument("--out", default=None)
    return parser


def run_ingest(args) -> int:
    settings = Settings.from_env(require_sec_user_agent=True)
    opts = IngestOptions(
        workers=args.workers,
        resume=args.resume,
        manifest_path=Path(args.manifest) if args.manifest else None,
        xml_cache_dir=Path(args.xml_cache_dir) if args.xml_cache_dir else None,
        window=args.window,
        max_retries=args.max_retries,
    )
    out_path, row_count = build_and_persist_modeling_table(
        args.start, args.end, settings, out_dir=args.out, ingest_options=opts
    )
    frame = __import__("pandas").read_parquet(out_path)
    print(f"Modeling parquet: {out_path}")
    print(f"Row count: {row_count}")
    print(frame.head().to_string(index=False))
    return 0


def run_scan(args) -> int:
    settings = Settings.from_env(require_sec_user_agent=True)
    out_path = run_daily_scan(args.date, args.top, args.min_prob, args.out, settings)
    print(f"Scan output: {out_path}")
    print(f"Markdown summary: {Path(out_path).with_suffix('.md')}")
    return 0


def run_train(args) -> int:
    run_dir = train_from_table(args.table, args.label, out_dir=args.out)
    print(f"Model run: {run_dir}")
    return 0


def run_backtest(args) -> int:
    if args.strategy != "v1":
        raise RuntimeError("Only strategy `v1` is implemented in this revision.")
    settings = Settings.from_env(require_sec_user_agent=False)
    summary, report_dir, _ = run_v1_backtest(args.models, args.start, args.end, settings, out_dir=args.out)
    print(json.dumps(summary, indent=2))
    print(f"Report dir: {report_dir}")
    return 0


def main() -> int:
    load_repo_dotenv()
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "ingest":
        return run_ingest(args)
    if args.command == "scan":
        return run_scan(args)
    if args.command == "train":
        return run_train(args)
    if args.command == "backtest":
        return run_backtest(args)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
