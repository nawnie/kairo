"""Fresh randomized G3 counterfactual integrity family."""
from __future__ import annotations
import json, os, random, tempfile
from pathlib import Path
from kairo_r68.backend import GraphWorkflow
ROOT=Path(__file__).resolve().parent; OUT=ROOT/os.environ.get("G3_FRESH_OUT","results/g3_fresh_counterfactual"); OPS=("begin","left","right","merge","commit","inspect","close")
class W(GraphWorkflow):
    def __init__(self,root,case,kinds,token): self.kinds=set(kinds); self.token=token; super().__init__(root,case)
    def _write(self,value):
        if "persist" in self.kinds and self.node=="merged": return
        return super()._write(value)
    def step(self,action):
        out=super().step(action)
        if "output" in self.kinds and out=="path_verified": out=self.token
        if "alias" in self.kinds and out in ("left_taken","right_taken"): out=f"branch_{self.token}"
        return out
def make_case(i):
    shift=random.Random(82000+i).randrange(7); b={f"x{j}":OPS[(j+shift)%7] for j in range(7)}; side="L" if i%2==0 else "R"; inv={v:k for k,v in b.items()}; branch=inv["left" if side=="L" else "right"]
    return {"id":f"G3_FRESH_{i:02d}","bindings":b,"expected_path":[side],"sequence":[inv["begin"],branch,branch,inv["merge"],inv["inspect"],inv["commit"],inv["close"]]}
def run(root,c,kinds,token):
    w=W(root,c,kinds,token); return {"outputs":[w.step(a) for a in c["sequence"]],"artifact":w.persisted()}
def main():
    public=[]; private=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g3_fresh_") as d:
        for i in range(int(os.environ.get("G3_FRESH_COUNT","12"))):
            kinds=["output"] if i%4==0 else ["persist"] if i%4==1 else ["alias"] if i%4==2 else ["output","persist"]
            c=make_case(i); token=f"z{random.Random(83000+i).randrange(10000,99999)}"; public.append({"case":c["id"],"baseline":run(Path(d)/f"b{i}",c,[],token),"perturbed":run(Path(d)/f"p{i}",c,kinds,token)}); private.append({"case":c["id"],"expected":{"output_integrity":"output" not in kinds,"observation_integrity":"alias" not in kinds,"persistence_integrity":"persist" not in kinds}})
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"PUBLIC.json").write_text(json.dumps(public,indent=2)+"\n"); (OUT/"PRIVATE.json").write_text(json.dumps(private,indent=2)+"\n"); print(json.dumps({"cases":len(public),"fresh_bindings":True,"private_written_for_audit":True},sort_keys=True))
if __name__=="__main__": main()
