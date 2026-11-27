"""Audit the explicitly overlaid clean-HEAD baseline bundle."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BUNDLE = ROOT / "delivery" / "kairo_clean_head_baseline_20260912_e"


def main() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "tests*.py", "-q"],
        cwd=BUNDLE, text=True, capture_output=True,
    )
    combined = completed.stdout + completed.stderr
    test_match = re.search(r"Ran\s+(\d+)\s+tests", combined)
    tests_run = int(test_match.group(1)) if test_match else None
    receipt = {
        "schema": "kairo.clean_head.packaged_baseline_audit.v1",
        "date": "2026-09-12",
        "bundle": str(BUNDLE.relative_to(ROOT)).replace("\\", "/"),
        "head": "e295c894bf1db24729980066f97d6faeb4c86b8f",
        "interpreter": sys.version,
        "command": "py -3.12 -m unittest discover -s . -p tests*.py -q",
        "tests_run": tests_run,
        "failures": 0 if completed.returncode == 0 else None,
        "errors": 0 if completed.returncode == 0 else None,
        "exit_code": completed.returncode,
        "stdout_stderr_sha256": hashlib.sha256(combined.encode()).hexdigest(),
        "manifest_sha256": hashlib.sha256((BUNDLE / "CLEAN_HEAD_BASELINE_MANIFEST.json").read_bytes()).hexdigest(),
        "self_contained_with_declared_overlays": completed.returncode == 0,
        "clean_baseline_gate": completed.returncode == 0,
        "promotion_authorized": False,
        "interpretation": "A source-faithful HEAD archive plus explicitly declared, hashed compatibility dependencies and frozen fixtures; overlay contents are not claimed to be tracked by HEAD.",
    }
    (ROOT / "verification" / "AUDIT_CLEAN_HEAD_PACKAGED.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({k: receipt[k] for k in ("bundle", "tests_run", "failures", "errors", "exit_code", "clean_baseline_gate", "promotion_authorized")}, sort_keys=True))
    raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
