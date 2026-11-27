"""Independent audit of the history-ceiling receipt."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "verification" / "AUDIT_N1_HISTORY_CEILING.json"


def expected_label(word: list[str]) -> str:
    if not word:
        return "start"
    if len(word) == 1:
        return "new"
    if len(set(word)) == 1:
        return "repeat"
    if len(word) == 3 and word[0] == word[2]:
        return "return"
    if len(word) == 3 and len(set(word)) == 3:
        return "all_new3"
    if len(word) == 4 and word[0] == word[3]:
        return "revisit4"
    if len(word) == 4 and len(set(word)) == 4:
        return "all_new4"
    return "new"


def main() -> None:
    source = json.loads(SOURCE.read_text())
    rows = []
    for row in source["rows"]:
        # The experiment receipt stores expected labels but not words; derive
        # the corresponding abstract words from the fixed public test shape.
        words = [list("e"), list("ee"), list("ef"), list("efe"), list("efg"), list("efge"), list("efgh")]
        expected = [expected_label(word) for word in words]
        expected_match = expected == row["expected"]
        matches = sum(a == b for a, b in zip(row["predictions"], expected))
        rows.append({"history": row["history"], "seed": row["seed"],
                     "expected_reconstructed": expected_match,
                     "matches": matches, "accuracy": matches / len(expected)})
    h3 = [r for r in rows if r["history"] == 3]
    h4 = [r for r in rows if r["history"] == 4]
    out = {
        "schema": "kairo.n1.history.ceiling.independent.audit.v1",
        "date": "2026-09-12", "source_receipt": "verification/AUDIT_N1_HISTORY_CEILING.json",
        "source_receipt_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "rows": len(rows), "expected_reconstructed": all(r["expected_reconstructed"] for r in rows),
        "history3_mean": sum(r["accuracy"] for r in h3) / len(h3),
        "history4_mean": sum(r["accuracy"] for r in h4) / len(h4),
        "history3_never_exact": all(r["accuracy"] < 1.0 for r in h3),
        "history4_all_exact": all(r["accuracy"] == 1.0 for r in h4),
        "independent_implementation": True, "promotion_authorized": False,
        "rows_detail": rows,
    }
    out_path = ROOT / "verification" / "AUDIT_N1_HISTORY_CEILING_INDEPENDENT.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("rows", "expected_reconstructed", "history3_mean", "history4_mean", "history3_never_exact", "history4_all_exact", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
