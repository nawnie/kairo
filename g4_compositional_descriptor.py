"""Bounded public-only compositional descriptor learner (G4)."""
from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g4_compositional_descriptor"


class CompositionalLearner:
    def __init__(self):
        self.rows = []
        self.hypothesis = None

    def observe(self, descriptor, path):
        self.rows.append((dict(descriptor), tuple(path)))

    def fit(self):
        by_descriptor = {}
        for descriptor, path in self.rows:
            key = tuple(sorted(descriptor.items()))
            by_descriptor.setdefault(key, set()).add(path)
        if any(len(paths) > 1 for paths in by_descriptor.values()):
            self.hypothesis = None
            return
        fields = tuple(self.rows[0][0])
        candidates = []
        seen = set()
        for op in ("and", "or", "xor"):
            for left, right in itertools.permutations(fields, 2):
                def predict(row, op=op, left=left, right=right):
                    a = row[left] == "v1"; b = row[right] == "v1"
                    value = (a and b) if op == "and" else ((a or b) if op == "or" else (a != b))
                    return ("R",) if value else ("L",)
                key = (op, frozenset((left, right)))
                if key not in seen and all(predict(descriptor) == path for descriptor, path in self.rows):
                    seen.add(key)
                    candidates.append((op, left, right, predict))
        self.hypothesis = candidates[0] if len(candidates) == 1 else None

    def replay(self, descriptor):
        if self.hypothesis is None:
            return None
        return self.hypothesis[3](descriptor)


def main():
    train = [
        {"context": "train_01", "descriptor": {"axis_a": "v0", "axis_b": "v1"}, "path": ["R"]},
        {"context": "train_10", "descriptor": {"axis_a": "v1", "axis_b": "v0"}, "path": ["R"]},
        {"context": "train_11", "descriptor": {"axis_a": "v1", "axis_b": "v1"}, "path": ["L"]},
    ]
    heldout = {"context": "held_00_new_id", "descriptor": {"axis_a": "v0", "axis_b": "v0"}, "path": ["L"]}
    learner = CompositionalLearner()
    for row in train:
        learner.observe(row["descriptor"], row["path"])
    learner.fit()
    replay = learner.replay(heldout["descriptor"])
    learner.observe(heldout["descriptor"], heldout["path"])
    conflict_descriptor = {"axis_a": "v1", "axis_b": "v1"}
    learner.observe(conflict_descriptor, ("R",))
    learner.fit()
    conflict_replay = learner.replay(conflict_descriptor)
    RUN.mkdir(parents=True, exist_ok=True)
    public = {"schema": "kairo.g4.compositional.public.v1", "train": [{k: v for k, v in row.items() if k != "path"} for row in train], "heldout": {k: v for k, v in heldout.items() if k != "path"}, "predicted_heldout": replay, "conflict_descriptor": conflict_descriptor, "conflict_replay": conflict_replay, "explicit_context_key_used": False, "promotion_authorized": False}
    private = {"heldout_path": heldout["path"], "conflict_expected": None}
    (RUN / "PUBLIC_RESULT.json").write_text(json.dumps(public, indent=2) + "\n")
    (RUN / "PRIVATE_EXPECTATIONS.json").write_text(json.dumps(private, indent=2) + "\n")
    receipt = {"schema": "kairo.g4.compositional.audit.v1", "heldout_new_context": True, "heldout_expected": heldout["path"], "heldout_replayed": replay, "heldout_passed": replay == tuple(heldout["path"]), "conflict_replayed": conflict_replay, "conflict_abstained": conflict_replay is None, "train_rows": len(train), "acquisition_queries": len(train), "replay_actions": 1, "validation_queries": 2, "explicit_context_key_used": False, "private_expectations_loaded_by_learner": False, "promotion_authorized": False, "source_hash": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "interpretation": "A preregistered public XOR hypothesis generalized to one unseen descriptor/context combination and abstained after contradiction; bounded compositional descriptor evidence only."}
    (ROOT / "verification" / "AUDIT_G4_COMPOSITIONAL_DESCRIPTOR.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({k: receipt[k] for k in ("heldout_passed", "conflict_abstained", "explicit_context_key_used", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
