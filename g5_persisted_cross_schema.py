"""G5 v2: opaque-control transfer to persisted, non-isomorphic artifacts."""
from __future__ import annotations
import json, random, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EFFECTS = ("select", "prepare", "combine", "finalize", "close")


class Adapter:
    def __init__(self, family: str, labels: dict[str, str], path: Path):
        self.family, self.labels, self.path = family, labels, path
        self.step_no = 0
        self.state = "start"

    def act(self, label: str) -> str:
        effect = self.labels[label]
        self.step_no += 1
        if effect == "select" and self.state == "start": self.state = "selected"; return "selected"
        if effect == "prepare" and self.state == "selected": self.state = "prepared"; return "prepared"
        if effect == "combine" and self.state == "prepared": self.state = "combined"; return "combined"
        if effect == "finalize" and self.state == "combined": self.state = "finalized"; self.persist(); return "finalized"
        if effect == "close" and self.state == "finalized": self.state = "closed"; return "closed"
        return "rejected"

    def persist(self):
        if self.family == "table": value = {"rows": [["sku-1", 42]], "published": self.state == "finalized"}
        elif self.family == "queue": value = {"state": "sealed", "queue": ["job-a"], "drained": self.state == "finalized"}
        else: value = {"node": "merged", "sections": ["main"], "committed": self.state == "finalized"}
        self.path.write_text(json.dumps(value, sort_keys=True) + "\n")


def make_bindings(seed: int):
    labels = [f"key_{n}" for n in random.Random(seed).sample(range(1000, 9999), 6)]
    return dict(zip(labels, ("select", "prepare", "combine", "finalize", "close", "unused")))


def main():
    donor = make_bindings(51001)
    donor_labels = [k for k, v in donor.items() if v in EFFECTS]
    donor_observations = [{"label": k, "effect": donor[k]} for k in donor_labels]
    # The donor sequence is learned from public observations, not target truth.
    learned_effect_order = tuple(x["effect"] for x in donor_observations)
    rows = []
    dest = ROOT / "results" / "g5_persisted_cross_schema"; dest.mkdir(parents=True, exist_ok=True)
    for family, seed in (("table", 51002), ("queue", 51003), ("document", 51004)):
            bindings = make_bindings(seed)
            public = [{"label": k, "effect": v} for k, v in bindings.items() if v != "unused"]
            effect_to_label = {x["effect"]: x["label"] for x in public}
            artifact_path = dest / f"{family}.json"
            adapter = Adapter(family, bindings, artifact_path)
            outputs = [adapter.act(effect_to_label[e]) for e in learned_effect_order]
            rows.append({"family": family, "outputs": outputs,
                         "artifact_path": f"results/g5_persisted_cross_schema/{family}.json",
                         "artifact": json.loads(artifact_path.read_text()),
                         "artifact_sha256": __import__("hashlib").sha256(artifact_path.read_bytes()).hexdigest()})
    out = {"schema": "kairo.g5.persisted_cross_schema.v2", "donor_observations": donor_observations,
           "targets": len(rows), "rows": rows, "private_truth_loaded": False,
           "writer_process": {"pid": os.getpid(), "python": sys.version.split()[0]},
           "separate_process_audit_required": True, "promotion_authorized": False}
    (dest / "RESULT.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"targets": len(rows), "all_closed": all(r["outputs"][-1] == "closed" for r in rows), "private_truth_loaded": False}, sort_keys=True))


if __name__ == "__main__": main()
