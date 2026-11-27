"""Public-only baseline-relative learner for mechanism variation."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent; RUN=ROOT/"results"/"g3_mechanism_variation"
def feat(x):
    b=x["baseline"]; r=x["rows"]["competent_replay_reacquisition"]; bo=b["outputs"]; ro=r["outputs"]; return (tuple(i for i,(a,z) in enumerate(zip(bo,ro)) if a!=z),int(b["artifact"]!=r["artifact"]))
def main():
    d=json.loads((RUN/"PUBLIC_METRICS.json").read_text()); labels=json.loads((ROOT/"G3_MECHANISM_PUBLIC_CALIBRATION_LABELS.json").read_text()); cal={x["case"]:(feat(x),labels[x["case"]]) for x in d["rows"] if x["split"]=="calibration"}; none=next(v[0] for v in cal.values() if v[1]=="none"); deltas={label:(set(v[0])-set(none[0]),v[1] != none[1]) for v,label in cal.values() if label!="none"}; preds=[]
    for x in d["rows"]:
        if x["split"]=="heldout":
            observed=feat(x); found=[label for label,(positions,artifact) in deltas.items() if positions.issubset(set(observed[0])) and (not artifact or observed[1])]; preds.append({"case":x["case"],"diagnosis":sorted(found) if found else ("none" if not observed[0] and not observed[1] else "unknown")})
    (RUN/"LEARNER_PUBLIC.json").write_text(json.dumps({"schema":"kairo.g3.mechanism.public_learner.v1","private_key_loaded":False,"predictions":preds},indent=2)+"\n"); print(json.dumps({"predictions":len(preds),"private_key_loaded":False},sort_keys=True))
if __name__=="__main__": main()
