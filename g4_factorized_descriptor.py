"""Bounded G4 descriptor transfer with nuisance fields and unseen IDs."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g4_factorized_descriptor"


class FactorizedLearner:
    def __init__(self):
        self.rows = []
        self.field_maps = {}

    def observe(self, descriptor, path):
        self.rows.append((dict(descriptor), tuple(path)))

    def fit(self):
        self.field_maps = {}
        for key in self.rows[0][0]:
            mapping = {}
            conflicts = set()
            for descriptor, path in self.rows:
                value = descriptor[key]
                if value in conflicts:
                    continue
                if value in mapping and mapping[value] != path:
                    conflicts.add(value)
                    mapping.pop(value, None)
                    continue
                mapping[value] = path
            self.field_maps[key] = {value: path for value, path in mapping.items() if value not in conflicts}

    def replay(self, descriptor):
        candidates = [(key, mapping[descriptor[key]]) for key, mapping in self.field_maps.items() if descriptor[key] in mapping]
        paths = {path for _, path in candidates}
        return next(iter(paths)) if len(paths) == 1 else None


def main():
    train = []
    for i, mode in enumerate(("left", "right", "left", "right", "left", "right")):
        train.append({"context": f"train_{i}", "descriptor": {"mode": mode, "nonce": f"nuisance_{i % 3}"}, "path": [mode[0].upper()]})
    heldout = [{"context": f"held_{i}", "descriptor": {"mode": mode, "nonce": f"n_held_{i}"}, "path": [mode[0].upper()]} for i, mode in enumerate(("right", "left", "right", "left", "right", "left"))]
    learner = FactorizedLearner()
    for row in train:
        learner.observe(row["descriptor"], row["path"])
    learner.fit()
    stable_fields = sorted(key for key, mapping in learner.field_maps.items() if mapping)
    predictions = [{"context": row["context"], "descriptor": row["descriptor"], "replayed": learner.replay(row["descriptor"]), "acquired": False} for row in heldout]
    learner.observe({"mode": "conflict", "nonce": "n_conflict_a"}, ("L",)); learner.observe({"mode": "conflict", "nonce": "n_conflict_b"}, ("R",)); learner.fit()
    predictions.append({"context": "conflict_unseen", "descriptor": {"mode": "conflict", "nonce": "n_conflict_new"}, "replayed": learner.replay({"mode": "conflict", "nonce": "n_conflict_new"}), "acquired": False})
    RUN.mkdir(parents=True, exist_ok=True)
    public_heldout = [{"context": row["context"], "descriptor": row["descriptor"]} for row in heldout]
    public_conflict = [{"descriptor": {"mode": "conflict", "nonce": "n_conflict_a"}, "path": ["L"]}, {"descriptor": {"mode": "conflict", "nonce": "n_conflict_b"}, "path": ["R"]}]
    (RUN / "PUBLIC_RESULT.json").write_text(json.dumps({"schema": "kairo.g4.factorized.public.v1", "train": train, "heldout": public_heldout, "public_conflict": public_conflict, "predictions": predictions, "explicit_context_key_used": False, "stable_fields": stable_fields}, indent=2) + "\n")
    (RUN / "PRIVATE_EXPECTATIONS.json").write_text(json.dumps({"heldout": heldout, "conflict_expected": None}, indent=2) + "\n")
    print(json.dumps({"train": len(train), "heldout": len(heldout), "predictions": len(predictions), "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "promotion_eligible": False}, sort_keys=True))


if __name__ == "__main__":
    main()
