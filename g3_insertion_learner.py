"""Public-only learner using insertion context, not absolute positions."""
import difflib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_insertion_variation"


def signature(item):
    base = item["baseline"]["outputs"]
    replay = item["rows"]["competent_replay_reacquisition"]["outputs"]
    kinds = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=base, b=replay, autojunk=False).get_opcodes():
        if tag not in ("insert", "replace"):
            continue
        context = base[i1:i2]
        if "path_verified" in context:
            kinds.add("unknown_output_transformation")
        if {"left_taken", "right_taken"} & set(context):
            kinds.add("observation_alias")
        if tag == "insert" and i1 == i2 and i1 > 0 and base[i1 - 1] == "path_verified":
            kinds.add("unknown_output_transformation")
        if tag == "insert" and i1 == i2 and i1 > 0 and base[i1 - 1] in ("left_taken", "right_taken"):
            kinds.add("observation_alias")
    if item["baseline"]["artifact"] != item["rows"]["competent_replay_reacquisition"]["artifact"]:
        kinds.add("persistence_update_suppressed")
    return tuple(sorted(kinds))


def main():
    data = json.loads((RUN / "PUBLIC_METRICS.json").read_text())
    labels = json.loads((RUN / "CALIBRATION_LABELS.json").read_text())
    prototypes = {signature(item): labels[item["case"]] for item in data["rows"] if item["split"] == "calibration"}
    predictions = [{"case": item["case"], "diagnosis": prototypes.get(signature(item), "unknown"), "signature": list(signature(item))} for item in data["rows"] if item["split"] == "heldout"]
    out = {"schema": "kairo.g3.insertion_variation.learner.v1", "private_key_loaded": False, "representation": "sequence-alignment-insertion-context-plus-artifact-delta", "predictions": predictions}
    (RUN / "LEARNER_PUBLIC.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"predictions": len(predictions), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
