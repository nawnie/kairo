"""G5 non-isomorphic artifact-reader and mutation control."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def families():
    return [
        {"id": "graph", "artifact": {"node": "merged", "pathway": ["L"], "committed": True}, "mutate": lambda x: x.update({"committed": False}), "reader": lambda x: x == {"node": "merged", "pathway": ["L"], "committed": True}},
        {"id": "table", "artifact": {"rows": [["sku-1", 42], ["sku-2", 17]], "published": True}, "mutate": lambda x: x["rows"].reverse(), "reader": lambda x: x == {"rows": [["sku-1", 42], ["sku-2", 17]], "published": True}},
        {"id": "queue", "artifact": {"state": "released", "queue": ["job-a", "job-b"], "drained": True}, "mutate": lambda x: x.update({"drained": False}), "reader": lambda x: x == {"state": "released", "queue": ["job-a", "job-b"], "drained": True}},
    ]


def main():
    rows = []
    for family in families():
        clean = copy.deepcopy(family["artifact"])
        mutated = copy.deepcopy(clean)
        family["mutate"](mutated)
        rows.append({"family": family["id"], "clean_accepted": family["reader"](clean), "mutation_rejected": not family["reader"](mutated), "clean_sha256": hashlib.sha256(json.dumps(clean, sort_keys=True).encode()).hexdigest(), "mutated_sha256": hashlib.sha256(json.dumps(mutated, sort_keys=True).encode()).hexdigest()})
    out = {
        "schema": "kairo.g5.nonisomorphic.artifacts.v1", "date": "2026-09-12",
        "families": len(rows), "rows": rows,
        "clean_acceptance": all(r["clean_accepted"] for r in rows),
        "mutation_rejection": all(r["mutation_rejected"] for r in rows),
        "learner_transfer_tested": False, "promotion_authorized": False,
        "interpretation": "Three non-isomorphic artifact schemas pass clean-reader acceptance and deliberate mutation rejection. This is a reader integrity control; it does not establish learner transfer across schemas."
    }
    (ROOT / "verification" / "AUDIT_G5_NONISOMORPHIC_ARTIFACTS.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("families", "clean_acceptance", "mutation_rejection", "learner_transfer_tested", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
