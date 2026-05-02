"""CLI entrypoint for the edgar-edge workflow."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edgar_edge.config import Settings
from edgar_edge.ingest.persist import build_and_persist_modeling_table
from edgar_edge.model.train import train_from_table


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="edgar-edge", description="Form 4 signal scanner")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", help="Fetch Form 4 filings")
    ingest_parser.add_argument("--start", required=True)
    ingest_parser.add_argument("--end", required=True)
    ingest_parser.add_argument("--out", default="data/processed")

    scan_parser = subparsers.add_parser("scan", help="Validate scanner wiring")
    scan_parser.add_argument("--date", default="today")
    scan_parser.add_argument("--top", type=int, default=5)
    scan_parser.add_argument("--min-prob", type=float, default=0.35)
    scan_parser.add_argument("--out", default="out/today.json")

    train_parser = subparsers.add_parser("train", help="Train calibrated bucket models")
    train_parser.add_argument("--table", default="data/processed/modeling_table_*.parquet")
    train_parser.add_argument("--label", default="label_21_big")
    train_parser.add_argument("--out", default="models")
    subparsers.add_parser("backtest", help="Backtest pipeline placeholder")
    return parser


def run_ingest(args) -> int:
    settings = Settings.from_env(require_sec_user_agent=True)
    out_path, row_count = build_and_persist_modeling_table(args.start, args.end, settings, out_dir=args.out)
    frame = __import__("pandas").read_parquet(out_path)
    print(f"Modeling parquet: {out_path}")
    print(f"Row count: {row_count}")
    print(frame.head().to_string(index=False))
    return 0


def run_train(args) -> int:
    run_dir = train_from_table(args.table, args.label, out_dir=args.out)
    print(f"Model run: {run_dir}")
    return 0


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "ingest":
        return run_ingest(args)
    if args.command == "train":
        return run_train(args)
    print(f"edgar-edge scaffold ready for command: {args.command}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
