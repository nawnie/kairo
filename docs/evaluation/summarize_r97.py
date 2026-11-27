"""Summarize the frozen R97 comparison receipt without exporting case data."""

import argparse
import hashlib
import json
from pathlib import Path


RECEIPT = "R97_TTT_EXPANDED_SUITE_V2_RECEIPT_2026-09-24.json"
DIGEST = "d57ee7e984e488b62981b71ddb09ad0d4ed2937289207a7ecf7a3bd927780a40"
LEARNERS = {
    "r11_observation_table": "Kairo R11 observation table",
    "r97_classical_discrimination_tree": "Kairo R97 discrimination tree",
    "learnlib_ttt": "LearnLib TTT",
}


def summarize(path: Path) -> dict:
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != DIGEST:
        raise ValueError("Input does not match the frozen v2 receipt SHA-256.")
    receipt = json.loads(payload)
    cases = receipt["cases"]
    totals = []
    for key, label in LEARNERS.items():
        records = [case["learners"][key] for case in cases]
        totals.append({
            "learner": label,
            "exact_models": sum(row["exact_equivalence"] is True for row in records),
            "targets": len(records),
            "membership_queries": sum(row["membership_queries"] for row in records),
            "input_symbols": sum(row["input_symbols"] for row in records),
        })
    return {
        "experiment": "Expanded R97 exact finite-state comparison, v2",
        "receipt": RECEIPT,
        "receipt_sha256": DIGEST,
        "source_revision": receipt["source_revision"],
        "protocol_sha256": receipt["protocol_sha256"],
        "freeze_sha256": receipt["freeze_sha256"],
        "targets": len(cases),
        "results": totals,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--output", type=Path, help="Destination for aggregate JSON")
    args = parser.parse_args()
    result = json.dumps(summarize(args.receipt), indent=2) + "\n"
    if args.output:
        args.output.write_text(result, encoding="utf-8", newline="\n")
    else:
        print(result, end="")
