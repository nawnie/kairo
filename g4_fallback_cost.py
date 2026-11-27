"""Measure the cost of safe fallback after a signature conflict."""
from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ACTION_COST = 7
ACQUISITION_COST = 1


def main():
    # A and C collide on the observed signature but need different paths.
    wrong_replay = {"path": "R", "correct": False,
                    "actions": ACTION_COST, "acquisitions": 0}
    safe_abstention = {"path": None, "correct": None,
                       "actions": 0, "acquisitions": 0,
                       "abstained": True}
    safe_fallback = {"path": "L", "correct": True,
                     "actions": ACTION_COST, "acquisitions": ACQUISITION_COST,
                     "abstained": True}
    out = {
        "schema": "kairo.g4.fallback.cost.v1", "capacity": 2,
        "wrong_compressed_replay": wrong_replay,
        "conflict_aware_abstention": safe_abstention,
        "conflict_aware_after_fallback": safe_fallback,
        "fallback_extra_cost_vs_wrong_replay": (safe_fallback["actions"] + safe_fallback["acquisitions"] - wrong_replay["actions"]),
        "silent_wrong_result_prevented": safe_fallback["correct"] and not wrong_replay["correct"],
        "promotion_authorized": False,
        "interpretation": "Safe fallback adds one acquisition cost relative to a wrong compressed replay in this toy accounting; it is preferable on correctness/safety grounds, not yet an efficiency win."
    }
    (ROOT / "verification" / "AUDIT_G4_FALLBACK_COST.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("fallback_extra_cost_vs_wrong_replay", "silent_wrong_result_prevented", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
