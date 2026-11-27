"""Independent generated-family check for the conflict-aware G4 candidate."""
from __future__ import annotations

import hashlib
import json
import random
from collections import OrderedDict
from pathlib import Path


ROOT = Path(__file__).resolve().parent


class Candidate:
    def __init__(self, capacity=3):
        self.capacity = capacity
        self.context_signature = {}
        self.signature_path = OrderedDict()
        self.ambiguous = set()
        self.acquisitions = 0

    def observe(self, context, signature, path):
        signature, path = tuple(signature), tuple(path)
        self.context_signature[context] = signature
        prior = self.signature_path.get(signature)
        if prior is not None and prior != path:
            self.ambiguous.add(signature)
        else:
            self.signature_path[signature] = path
        self.signature_path.move_to_end(signature)
        while len(self.signature_path) > self.capacity:
            self.signature_path.popitem(last=False)
        self.acquisitions += 1

    def propose(self, context):
        signature = self.context_signature.get(context)
        if signature in self.ambiguous:
            return None
        return self.signature_path.get(signature)


def generate_family(seed):
    rng = random.Random(seed)
    labels = rng.sample([f"sig_{i}" for i in range(30)], 4)
    paths = [tuple(rng.choice(("L", "R")) for _ in range(rng.choice((1, 2)))) for _ in range(4)]
    return [{"context": f"F{seed}_{i}", "signature": (labels[i], "stable"), "path": paths[i]} for i in range(4)]


def main():
    families = [generate_family(seed) for seed in (22001, 22002, 22003, 22004, 22005)]
    rows = []
    for family in families:
        learner = Candidate(capacity=3)
        for item in family[:3]:
            learner.observe(item["context"], item["signature"], item["path"])
        for item in family[:3]:
            proposal = learner.propose(item["context"])
            rows.append({"family": family[0]["context"].split("_")[0], "context": item["context"], "replayed": proposal, "expected": item["path"], "passed": proposal == item["path"]})
        conflict = family[3]
        learner.observe("conflict", family[0]["signature"], tuple("R" if x == "L" else "L" for x in family[0]["path"]))
        proposal = learner.propose("conflict")
        rows.append({"family": family[0]["context"].split("_")[0], "context": "conflict", "replayed": proposal, "expected": None, "observed_conflicting_path": list(family[0]["path"]), "passed": proposal is None, "expected_behavior": "abstain_on_conflict"})
    out = {
        "schema": "kairo.g4.unfamiliar.generated.v1", "date": "2026-09-12",
        "generator": "independent standard-library seeded generator", "family_seeds": [22001, 22002, 22003, 22004, 22005],
        "families": len(families), "rows": len(rows),
        "normal_replays": sum(r["passed"] for r in rows if r["context"] != "conflict"),
        "normal_replay_count": sum(r["context"] != "conflict" for r in rows),
        "conflict_abstentions": sum(r["passed"] for r in rows if r["context"] == "conflict"),
        "conflict_count": sum(r["context"] == "conflict" for r in rows),
        "all_gates_passed": all(r["passed"] for r in rows), "promotion_authorized": False,
        "interpretation": "The conflict-aware candidate replays generated unambiguous signatures and abstains on generated conflicting signatures. This tests the data-structure boundary, not autonomous discovery or broad continual learning.",
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "rows_detail": rows,
    }
    (ROOT / "verification" / "AUDIT_G4_UNFAMILIAR_GENERATED.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("families", "normal_replays", "normal_replay_count", "conflict_abstentions", "conflict_count", "all_gates_passed", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
