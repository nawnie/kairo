"""Bounded service entry point; default operation is one observable cycle."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .daemon import AssistantDaemon, Mode


def run_once(state_dir: Path, files: list[Path] = ()) -> dict:
    daemon = AssistantDaemon(state_dir)
    daemon.set_mode(Mode.WATCH)
    daemon.scan_files(list(files))
    item = daemon.explore_one()
    daemon.set_mode(Mode.SLEEP)
    snapshot = daemon.snapshot()
    snapshot["cycle"] = "one-shot"
    snapshot["triaged_item"] = item
    return snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one bounded Kairo assistant cycle")
    parser.add_argument("state_dir", type=Path)
    parser.add_argument("--file", action="append", type=Path, default=[])
    args = parser.parse_args()
    print(json.dumps(run_once(args.state_dir, args.file), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
