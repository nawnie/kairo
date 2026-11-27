"""Learner subprocess for G4; accepts only the public descriptor payload."""
import json
import sys

class FactorizedLearner:
    def __init__(self): self.rows = []; self.field_maps = {}
    def observe(self, descriptor, path): self.rows.append((dict(descriptor), tuple(path)))
    def fit(self):
        self.field_maps = {}
        for key in self.rows[0][0]:
            mapping = {}; conflicts = set()
            for descriptor, path in self.rows:
                value = descriptor[key]
                if value in conflicts: continue
                if value in mapping and mapping[value] != path:
                    conflicts.add(value); mapping.pop(value, None); continue
                mapping[value] = path
            self.field_maps[key] = {value: path for value, path in mapping.items() if value not in conflicts}
    def replay(self, descriptor):
        candidates = [mapping[descriptor[key]] for key, mapping in self.field_maps.items() if descriptor[key] in mapping]
        paths = set(candidates)
        return next(iter(paths)) if len(paths) == 1 else None

def main():
    public = json.loads(open(sys.argv[1], encoding="utf-8").read())
    learner = FactorizedLearner()
    for row in public["train"]: learner.observe(row["descriptor"], row["path"])
    learner.fit()
    stable_fields = sorted(key for key, mapping in learner.field_maps.items() if mapping)
    for row in public.get("public_conflict", []): learner.observe(row["descriptor"], row["path"])
    learner.fit()
    predictions = [{"context": row["context"], "replayed": learner.replay(row["descriptor"])} for row in public["heldout"]]
    predictions.append({"context": "conflict_unseen", "replayed": learner.replay({"mode": "conflict", "nonce": "n_conflict_new"})})
    with open(sys.argv[2], "w", encoding="utf-8") as handle: json.dump({"schema": "kairo.g4.factorized.runtime.learner.v1", "predictions": predictions, "stable_fields": stable_fields, "private_key_loaded": False}, handle, indent=2)

if __name__ == "__main__": main()
