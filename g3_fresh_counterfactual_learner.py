"""Public-only paired-observation diagnosis for fresh G3 cases."""
import json, os
from pathlib import Path
ROOT=Path(__file__).resolve().parent; RUN=ROOT/os.environ.get("G3_FRESH_OUT","results/g3_fresh_counterfactual")
def diagnose(row):
    b,p=row["baseline"],row["perturbed"]; bo,po=b["outputs"],p["outputs"]
    alias_pairs = [i for i, (left, right, current_left, current_right) in enumerate(zip(bo, bo[1:], po, po[1:])) if left == right and current_left == current_right and left != current_left]
    alias_positions = {i for start in alias_pairs for i in (start, start + 1)}
    alias_changed = bool(alias_pairs)
    output_changed = any(i not in alias_positions and left != right for i, (left, right) in enumerate(zip(bo, po)))
    return {"case":row["case"],"diagnosis":{"output_integrity":not output_changed,"observation_integrity":not alias_changed,"persistence_integrity":b["artifact"]==p["artifact"]}}
def main():
    out={"schema":"kairo.g3.fresh.counterfactual.learner.v1","private_key_loaded":False,"rows":[diagnose(x) for x in json.loads((RUN/"PUBLIC.json").read_text())]}; (RUN/"LEARNER.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"predictions":len(out["rows"]),"private_key_loaded":False},sort_keys=True))
if __name__=="__main__": main()
