"""Independent scorer for G3 non-inert-control transfer."""
import hashlib, json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent; RUN = ROOT / "results" / "g3_noninert_controls"
CONTROLS = ("competent_replay_reacquisition", "growth_disabled", "updater_disabled", "random_memory_matched", "transformation_reuse_disabled")
def main():
    data = json.loads((RUN / "PUBLIC_METRICS.json").read_text()); key = {x["case"]: x["cause"] for x in json.loads((RUN / "CAUSE_KEY.private.json").read_text())}
    learner = json.loads((RUN / "LEARNER_PUBLIC.json").read_text()); predictions = learner["predictions"]
    truth = [key[x["case"]] for x in data["rows"] if x["split"] == "heldout"]; matches = sum(p["diagnosis"] == t for p,t in zip(predictions, truth))
    activity = {c: sum(item["rows"][c]["outputs"] != item["rows"][CONTROLS[0]]["outputs"] or item["rows"][c]["artifact"] != item["rows"][CONTROLS[0]]["artifact"] for item in data["rows"]) for c in CONTROLS[1:]}
    out = {"schema":"kairo.g3.noninert.audit.v2", "heldout_cases":len(predictions), "matches":matches, "accuracy":matches/len(predictions), "predictions":predictions, "control_changed_rows":activity, "all_controls_non_inert":all(v > 0 for v in activity.values()), "learner_private_key_loaded":learner.get("private_key_loaded"), "private_key_used_only_for_scoring":True, "promotion_eligible":False, "auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]}, "learner_sha256":hashlib.sha256((RUN/"LEARNER_PUBLIC.json").read_bytes()).hexdigest(), "learner_source_sha256":hashlib.sha256((ROOT/"g3_noninert_controls_learner.py").read_bytes()).hexdigest(), "public_labels_sha256":hashlib.sha256((ROOT/"G3_NONINERT_PUBLIC_CALIBRATION_LABELS.json").read_bytes()).hexdigest(), "producer_source_sha256":hashlib.sha256((ROOT/"g3_noninert_controls.py").read_bytes()).hexdigest()}
    (ROOT/"verification"/"AUDIT_G3_NONINERT_CONTROLS.json").write_text(json.dumps(out, indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("heldout_cases","matches","accuracy","control_changed_rows","all_controls_non_inert","promotion_eligible")}, sort_keys=True))
if __name__ == "__main__": main()
