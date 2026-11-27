"""Bounded Kairo-on-Kairo dogfood receipt generator."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

from .service import run_once


def dogfood(target: Path, output: Path) -> dict:
    target = target.resolve()
    if not target.is_file():
        raise FileNotFoundError(str(target))
    with tempfile.TemporaryDirectory(prefix="kairo-dogfood-") as state:
        snapshot = run_once(Path(state), [target])
    receipt = {
        "schema": "kairo.assistant.dogfood.v1",
        "status": "observed_and_triaged",
        "source_path": str(target),
        "event_count": snapshot["event_count"],
        "event_type": snapshot["triaged_item"]["event_type"] if snapshot["triaged_item"] else None,
        "triaged_item": snapshot["triaged_item"],
        "source_sha256": snapshot["triaged_item"].get("source_sha256") if snapshot["triaged_item"] else None,
        "verified": False,
        "verification_note": "Observation and triage only; independent verification is still required.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description="Create one bounded Kairo dogfood receipt")
    parser.add_argument("target", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(dogfood(args.target, args.output), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
