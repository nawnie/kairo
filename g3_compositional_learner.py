"""Public-only additive learner for G3 compositions."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent; RUN=ROOT/"results"/"g3_compositional_transfer"
def feat(item):
    r=item["rows"]["competent_replay_reacquisition"]; return (int(any(x.startswith("verified_") for x in r["outputs"])),int(any(x.startswith("branch_") for x in r["outputs"])),int(not r["artifact"].get("committed",False)))
def main():
    d=json.loads((RUN/"PUBLIC_METRICS.json").read_text()); labels=json.loads((ROOT/"G3_COMPOSITIONAL_PUBLIC_CALIBRATION_LABELS.json").read_text()); cal={x["case"]:(feat(x),set(labels[x["case"]])) for x in d["rows"] if x["split"]=="calibration"}; none=next(v for v in cal.values() if not v[1]); deltas={cause:tuple(a-b for a,b in zip(v[0],none[0])) for v in cal.values() for cause in v[1]}; preds=[]
    for x in d["rows"]:
        if x["split"]!="heldout": continue
        v=feat(x); found=[cause for cause,delta in deltas.items() if all(dv==0 or (dv>0 and vv==nv+dv) for vv,nv,dv in zip(v,none[0],delta))]; preds.append({"case":x["case"],"diagnosis":sorted(found)})
    (RUN/"LEARNER_PUBLIC.json").write_text(json.dumps({"schema":"kairo.g3.compositional.public_learner.v1","private_key_loaded":False,"predictions":preds},indent=2)+"\n"); print(json.dumps({"predictions":len(preds),"private_key_loaded":False},sort_keys=True))
if __name__=="__main__": main()
