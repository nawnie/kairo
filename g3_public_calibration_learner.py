"""G3 learner using public calibration labels; never the private cause key."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent; RUN=ROOT/"results"/"g3_heldout"
CAL=json.loads((ROOT/"G3_PUBLIC_CALIBRATION_LABELS.json").read_text())
CONTROLS=("competent_replay_reacquisition","growth_disabled","updater_disabled","random_memory_matched","transformation_reuse_disabled")
def vector(rows,case):
    selected={r["control"]:r for r in rows if r["case"]==case}; base=selected[CONTROLS[0]]
    return tuple(int(base[k]) for k in ("output_transform_seen","observation_alias_seen","persistence_committed","commit_output_seen"))+tuple(int(selected[c]["exact_behavior"]) for c in CONTROLS)
def main():
    source=json.loads((RUN/"METRICS.json").read_text()); rows=source["rows"]; prototypes={case:(vector(rows,case),label) for case,label in CAL.items()}; predictions=[]
    for case in sorted({r["case"] for r in rows}):
        if case in CAL: continue
        v=vector(rows,case); nearest=min(prototypes.values(),key=lambda item:sum(a!=b for a,b in zip(v,item[0]))); predictions.append({"case":case,"diagnosis":nearest[1],"distance":sum(a!=b for a,b in zip(v,nearest[0]))})
    out={"schema":"kairo.g3.public_calibration.learner.v1","private_key_loaded":False,"calibration_cases":sorted(CAL),"heldout_predictions":predictions,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"calibration_sha256":hashlib.sha256((ROOT/"G3_PUBLIC_CALIBRATION_LABELS.json").read_bytes()).hexdigest()}; (RUN/"PUBLIC_CALIBRATION_LEARNER.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"predictions":len(predictions),"private_key_loaded":False},sort_keys=True))
if __name__=="__main__":main()
