"""Read-only H0 snapshot entry point."""

from pathlib import Path
import argparse
import json

from .daemon import AssistantDaemon


def stream_snapshot(daemon: AssistantDaemon, after_sequence: int = 0) -> dict:
    """Return an H1 read-only event slice with explicit sequence gaps."""
    events = daemon.watcher.stream(after_sequence)
    sequences = [event.sequence for event in events]
    boundaries = [after_sequence, *sequences]
    gaps = [(a, b) for a, b in zip(boundaries, boundaries[1:]) if b != a + 1]
    return {
        "after_sequence": after_sequence,
        "events": [event.__dict__ for event in events],
        "sequence_gaps": gaps,
        "gap_visible": bool(gaps),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Print a read-only Kairo assistant snapshot")
    parser.add_argument("state_dir", type=Path)
    parser.add_argument("--after-sequence", type=int, default=None,
                        help="emit the H1 event slice after this sequence")
    args = parser.parse_args()
    daemon = AssistantDaemon(args.state_dir)
    result = (stream_snapshot(daemon, args.after_sequence)
              if args.after_sequence is not None else daemon.snapshot())
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
