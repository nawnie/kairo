"""G3 paired baseline transfer with changed perturbation mechanisms."""
import json,random,tempfile
from pathlib import Path
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parent; RUN=ROOT/"results"/"g3_mechanism_variation"; OPS=("begin","left","right","merge","commit","inspect","close"); CONTROLS=("competent_replay_reacquisition","growth_disabled","updater_disabled","random_memory_matched","transformation_reuse_disabled"); CAUSES=("unknown_output_transformation","observation_alias","persistence_update_suppressed")
class W(GraphWorkflow):
    def __init__(self,root,case,cause,variant,control,token): self.kinds={cause} if isinstance(cause,str) else set(cause); self.variant=variant; self.control=control; self.token=token; self.ninspect=0; super().__init__(root,case)
    def _write(self,value):
        if "persistence_update_suppressed" in self.kinds and self.node=="merged":
            if self.variant=="heldout": value={**value,"committed":False}
            else: return
        return super()._write(value)
    def step(self,a):
        out=super().step(a)
        if out=="path_verified":
            self.ninspect+=1
            if "unknown_output_transformation" in self.kinds and not (self.control=="transformation_reuse_disabled" and self.ninspect > 1): return (f"verified_{self.token}" if self.variant=="calibration" else f"V2:{self.token[::-1]}")
        if "observation_alias" in self.kinds and out in ("left_taken","right_taken"): return (f"branch_{self.token}" if self.variant=="calibration" else f"OBS_ALIAS_{self.token.lower()}")
        return out
def make_case(split,i):
    pairs=((0,"L"),(1,"R"),(2,"L"),(3,"R"),(4,"L"),(5,"R"),(6,"L"),(0,"R"),(1,"L"),(2,"R"),(3,"L"),(4,"R")); shift,side=pairs[i+(0 if split=="calibration" else 4)]; b={f"m{j}":OPS[(j+shift)%7] for j in range(7)}; inv={v:k for k,v in b.items()}; chosen=inv["left" if side=="L" else "right"]; return {"id":f"G3_MECH_{split[:3].upper()}_{i:02d}","bindings":b,"expected_path":[side],"sequence":[inv["begin"],chosen,chosen,inv["merge"],inv["inspect"],inv["inspect"],inv["commit"],inv["close"]]}
def actions(c,control):
    s=list(c["sequence"]); inv={v:k for k,v in c["bindings"].items()}; side=inv["left"] if c["expected_path"]==["L"] else inv["right"]
    if control=="growth_disabled": s.remove(side)
    elif control=="updater_disabled": s.remove(inv["commit"])
    elif control=="random_memory_matched": s[s.index(side)]=inv["right"] if side==inv["left"] else inv["left"]
    return s
def run(c,cause,variant,control,root,token):
    w=W(root,c,cause,variant,control,token); out=[w.step(a) for a in actions(c,control)]; return {"outputs":out,"artifact":w.persisted()}
def main():
    cal=[(make_case("calibration",i),CAUSES[i] if i<3 else "none") for i in range(4)]; held=[(make_case("heldout",i),CAUSES[i%3] if i<3 else (CAUSES[(i-3)%3] if i<6 else (CAUSES if i==6 else "none"))) for i in range(8)]; public=[]; private=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g3_mech_") as d:
        for split,items in (("calibration",cal),("heldout",held)):
            for c,cause in items:
                token=f"m{random.Random(95000+len(public)).randrange(10000,99999)}"; base=run(c,"none",split,"competent_replay_reacquisition",Path(d)/f"{c['id']}_base",token); rows={x:run(c,cause,split,x,Path(d)/f"{c['id']}_{x}",token) for x in CONTROLS}; public.append({"split":split,"case":c["id"],"baseline":base,"rows":rows}); private.append({"case":c["id"],"cause":cause,"binding_side_signature":json.dumps([c["bindings"],c["expected_path"]],sort_keys=True)})
    RUN.mkdir(parents=True,exist_ok=True); (RUN/"PUBLIC_METRICS.json").write_text(json.dumps({"schema":"kairo.g3.mechanism.public.v1","rows":public},indent=2)+"\n"); (RUN/"CAUSE_KEY.private.json").write_text(json.dumps(private,indent=2)+"\n"); print(json.dumps({"calibration":4,"heldout":8,"unique_pairs":12},sort_keys=True))
if __name__=="__main__": main()
