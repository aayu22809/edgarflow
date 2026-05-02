"""CLI entrypoint for the edgar-edge workflow."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="edgar-edge", description="Form 4 signal scanner")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", help="Fetch Form 4 filings")
    ingest_parser.add_argument("--start", required=True)
    ingest_parser.add_argument("--end", required=True)

    scan_parser = subparsers.add_parser("scan", help="Validate scanner wiring")
    scan_parser.add_argument("--date", default="today")
    scan_parser.add_argument("--top", type=int, default=5)
    scan_parser.add_argument("--min-prob", type=float, default=0.35)
    scan_parser.add_argument("--out", default="out/today.json")

    subparsers.add_parser("train", help="Training pipeline placeholder")
    subparsers.add_parser("backtest", help="Backtest pipeline placeholder")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    print(f"edgar-edge scaffold ready for command: {args.command}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

