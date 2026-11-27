"""Public-only learner for the G3 non-inert-control experiment."""
import hashlib, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent; RUN = ROOT / "results" / "g3_noninert_controls"
CONTROLS = ("competent_replay_reacquisition", "growth_disabled", "updater_disabled", "random_memory_matched", "transformation_reuse_disabled")
def features(item):
    base = item["rows"][CONTROLS[0]]; rows = item["rows"]
    return (int(any(x.startswith("verified_") for x in base["outputs"])), int(any(x.startswith("branch_") for x in base["outputs"])), int(base["artifact"].get("committed", False))) + tuple(int(rows[c]["artifact"] != base["artifact"] or rows[c]["outputs"] != base["outputs"]) for c in CONTROLS[1:])
def main():
    data = json.loads((RUN / "PUBLIC_METRICS.json").read_text()); labels = json.loads((ROOT / "G3_NONINERT_PUBLIC_CALIBRATION_LABELS.json").read_text())
    calibration = {x["case"]: (features(x), labels[x["case"]]) for x in data["rows"] if x["split"] == "calibration"}
    predictions = []
    for item in data["rows"]:
        if item["split"] != "heldout": continue
        v = features(item); nearest = min(calibration.values(), key=lambda p: sum(a != b for a,b in zip(v, p[0])))
        predictions.append({"case":item["case"], "diagnosis":nearest[1], "distance":sum(a != b for a,b in zip(v, nearest[0]))})
    out = {"schema":"kairo.g3.noninert.public_learner.v1", "private_key_loaded":False, "calibration_labels":"G3_NONINERT_PUBLIC_CALIBRATION_LABELS.json", "predictions":predictions, "source_sha256":hashlib.sha256((ROOT/"g3_noninert_controls_learner.py").read_bytes()).hexdigest()}
    (RUN / "LEARNER_PUBLIC.json").write_text(json.dumps(out, indent=2) + "\n"); print(json.dumps({"predictions":len(predictions), "private_key_loaded":False}, sort_keys=True))
if __name__ == "__main__": main()
