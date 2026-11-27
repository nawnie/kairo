"""G3 combined-cause transfer with public calibration only."""
import hashlib,json
from pathlib import Path
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parent
OUT=ROOT/"results"/"g3_combined"
CONTROLS=("competent_replay_reacquisition","growth_disabled","updater_disabled","random_memory_matched","transformation_reuse_disabled")
class CombinedWorkflow(GraphWorkflow):
    def __init__(self,root,case,kinds): super().__init__(root,case); self.kinds=set(kinds)
    def step(self,a):
        op=self.bindings[a]
        if "persistence_update_suppressed" in self.kinds and op=="commit":
            old=self._write; self._write=lambda value: None
            try: out=super().step(a)
            finally: self._write=old
        else: out=super().step(a)
        if "observation_alias" in self.kinds and out in ("left_taken","right_taken"): out="branch_taken"
        if "unknown_output_transformation" in self.kinds and out=="path_verified": out="path_verified_transformed"
        return out
def actions(case,path,control):
    inv={v:k for k,v in case["bindings"].items()}; side=inv["left" if path==["L"] else "right"]; seq=[inv["begin"],side,side,inv["merge"],inv["inspect"],inv["commit"],inv["close"]]
    if control=="updater_disabled": seq.remove(inv["commit"])
    return seq
def vector(rows,case):
    selected={r["control"]:r for r in rows if r["case"]==case}; base=selected[CONTROLS[0]]
    return tuple(int(base[k]) for k in ("output_transform_seen","observation_alias_seen","persistence_committed","commit_output_seen"))+tuple(int(selected[c]["exact_behavior"]) for c in CONTROLS)
def main():
    specs=[("G3_C1",("unknown_output_transformation","observation_alias")),("G3_C2",("persistence_update_suppressed","observation_alias")),("G3_C3",("unknown_output_transformation","persistence_update_suppressed")),("G3_C4",("unknown_output_transformation","persistence_update_suppressed","observation_alias"))]; ops=["begin","left","right","merge","commit","inspect","reopen","close"]; rows=[]
    for i,(case_id,kinds) in enumerate(specs):
        shift=(i*3+1)%8; bindings={f"op_{j}":ops[(j+shift)%8] for j in range(8)}; case={"id":case_id,"bindings":bindings,"expected_path":["L" if i%2==0 else "R"]}
        for control in CONTROLS:
            work=CombinedWorkflow(OUT/f"{case_id}_{control}",case,kinds); outputs=[work.step(a) for a in actions(case,case["expected_path"],control)]; persisted=work.persisted(); rows.append({"case":case_id,"control":control,"outputs":outputs,"exact_behavior":outputs[-2:]==["committed","graph_closed"] if control!="updater_disabled" else False,"output_transform_seen":"path_verified_transformed" in outputs,"observation_alias_seen":"branch_taken" in outputs,"persistence_committed":bool(persisted.get("committed")),"commit_output_seen":"committed" in outputs})
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"METRICS.json").write_text(json.dumps({"schema":"kairo.g3.combined.metrics.v1","rows":rows,"cases":4,"controls":5},indent=2)+"\n")
    calibration=json.loads((ROOT/"G3_PUBLIC_CALIBRATION_LABELS.json").read_text()); old=json.loads((ROOT/"results"/"g3_heldout"/"METRICS.json").read_text())["rows"]; prototypes={c:(vector(old,c),label) for c,label in calibration.items()}; predictions=[]
    for case_id,_ in specs:
        v=vector(rows,case_id); nearest=min(prototypes.values(),key=lambda item:sum(a!=b for a,b in zip(v,item[0]))); predictions.append({"case":case_id,"diagnosis":nearest[1],"distance":sum(a!=b for a,b in zip(v,nearest[0]))})
    learner={"schema":"kairo.g3.combined.public_calibration.learner.v1","private_key_loaded":False,"predictions":predictions,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"calibration_sha256":hashlib.sha256((ROOT/"G3_PUBLIC_CALIBRATION_LABELS.json").read_bytes()).hexdigest()}; (OUT/"LEARNER.json").write_text(json.dumps(learner,indent=2)+"\n"); print(json.dumps({"predictions":len(predictions),"private_key_loaded":False},sort_keys=True))
if __name__=="__main__":main()
