"""Reconcile the separate-replay count without rerunning workflows or scoring."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "verification" / "AUDIT_G3_PROGRAM_SEMANTICS_20260923_DEV.json"
OUT = ROOT / "verification" / "RECHECK_G3_PROGRAM_SEMANTICS_REPLAY_20260923_DEV.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    report = json.loads(AUDIT.read_text(encoding="utf-8"))
    rows = report["replay_rows"]
    baseline = sum(row["baseline_match"] for row in rows)
    target = sum(row["target_match"] for row in rows)
    paired = sum(row["baseline_match"] and row["target_match"] for row in rows)
    correction = {
        "schema": "kairo.g3.program_semantics.replay_recheck.v1",
        "primary_audit_sha256": sha(AUDIT),
        "paired_cases": len(rows),
        "baseline_replay_matches": baseline,
        "target_replay_matches": target,
        "paired_replay_matches": paired,
        "workflow_replay_executions": baseline + target,
        "workflow_replay_matches": baseline + target,
        "receipt_count_bug": {
            "original_check": "paired_replay_matches == 56",
            "correct_check": "baseline_replay_matches == 28 and target_replay_matches == 28",
            "reason": "The primary audit stores one row per paired case, with separate baseline_match and target_match booleans.",
        },
        "replay_exact": len(rows) == 28 and baseline == 28 and target == 28 and paired == 28,
        "no_workflow_rerun": True,
        "no_rescoring": True,
        "promotion_eligible": False,
        "goal_achieved": False,
        "rechecker_process": {"pid": __import__("os").getpid(), "python": sys.version.split()[0]},
    }
    OUT.write_text(json.dumps(correction, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"paired_cases": len(rows), "baseline_replay_matches": baseline,
                      "target_replay_matches": target, "workflow_replays": baseline + target,
                      "replay_exact": correction["replay_exact"], "receipt": str(OUT)}, sort_keys=True))


if __name__ == "__main__":
    main()
