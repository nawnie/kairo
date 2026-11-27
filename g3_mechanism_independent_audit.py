"""Independent scorer for the fresh mechanism/order transfer fixture."""
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_mechanism_independent"


def main():
    d = json.loads((RUN / "PUBLIC_METRICS.json").read_text())
    key = json.loads((RUN / "CAUSE_KEY.private.json").read_text())
    labels = {x["case"]: set(x["cause"] if isinstance(x["cause"], list) else [x["cause"]]) for x in key}
    learner = json.loads((RUN / "LEARNER_PUBLIC.json").read_text())
    rows = []
    for x in learner["predictions"]:
        got = set(x["diagnosis"] if isinstance(x["diagnosis"], list) else [x["diagnosis"]])
        rows.append({"case": x["case"], "diagnosis": x["diagnosis"], "expected": sorted(labels[x["case"]]), "match": got == labels[x["case"]]})
    controls = ("growth_disabled", "updater_disabled", "random_memory_matched", "transformation_reuse_disabled")
    activity = {c: sum(x["rows"][c] != x["rows"]["competent_replay_reacquisition"] for x in d["rows"]) for c in controls}
    out = {"schema": "kairo.g3.mechanism.independent.audit.v1", "heldout_cases": len(rows), "matches": sum(x["match"] for x in rows),
           "accuracy": sum(x["match"] for x in rows) / len(rows), "rows": rows,
           "unique_binding_side_pairs": len({json.dumps(x["case"], sort_keys=True) for x in d["rows"]}) == len(d["rows"]),
           "all_controls_non_inert": all(v > 0 for v in activity.values()), "control_changed_rows": activity,
           "event_positions_varied": len({len(x["baseline"]["outputs"]) for x in d["rows"]}) > 2,
           "learner_private_key_loaded": learner.get("private_key_loaded"), "private_key_used_only_for_scoring": True,
           "public_metrics_sha256": hashlib.sha256((RUN / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
           "source_hashes": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("g3_mechanism_independent.py", "g3_mechanism_independent_learner.py", "g3_mechanism_independent_audit.py")},
           "promotion_eligible": False, "auditor_process": {"pid": os.getpid(), "python": sys.version.split()[0]}}
    (ROOT / "verification" / "AUDIT_G3_MECHANISM_INDEPENDENT.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("heldout_cases", "matches", "accuracy", "all_controls_non_inert", "event_positions_varied", "promotion_eligible")}, sort_keys=True))


if __name__ == "__main__":
    main()
