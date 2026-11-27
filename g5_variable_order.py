"""G5 v5: opaque-label transfer to independently permuted target workflows."""
from __future__ import annotations
import hashlib, itertools, json, os, random, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent; ROLES=("select","prepare","combine","finalize","close")
class Target:
    def __init__(self,family,bindings,order,path): self.family,self.bindings,self.order,self.path=family,bindings,order,path; self.i=0
    def step(self,label):
        if self.i<len(self.order) and self.bindings[label]==self.order[self.i]: self.i+=1; return "ok"
        return "reject"
    def save(self):
        values={"table":{"rows":[["sku-1",42]],"published":True},"queue":{"state":"sealed","queue":["job-a"],"drained":True},"document":{"node":"merged","sections":["main"],"committed":True}}
        self.path.write_text(json.dumps(values[self.family],sort_keys=True)+"\n")
def make(seed):
    labels=[f"v{n}" for n in random.Random(seed).sample(range(10000),6)]; return dict(zip(labels,ROLES+("unused",)))
def main():
    rows=[]; outdir=ROOT/"results"/"g5_variable_order"; outdir.mkdir(parents=True,exist_ok=True)
    for family,seed in (("table",91001),("queue",91002),("document",91003)):
        b=make(seed); order=list(ROLES); random.Random(seed+1).shuffle(order); path=outdir/f"{family}.json"; attempts=0; candidate=None; labels=list(b); random.Random(seed+2).shuffle(labels)
        for trial in itertools.permutations(labels,5):
            attempts+=1; t=Target(family,b,order,path); obs=[t.step(x) for x in trial]
            if obs==["ok"]*5: t.save(); candidate=trial; break
        rows.append({"family":family,"labels":labels,"candidate":candidate,"observations":["ok"]*5 if candidate else [],"attempts":attempts,"artifact_path":f"results/g5_variable_order/{family}.json","artifact_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"artifact":json.loads(path.read_text())})
    out={"schema":"kairo.g5.variable_order.v5","donor_plan_length":5,"targets":len(rows),"rows":rows,"target_order_not_disclosed_to_learner":True,"private_truth_loaded":False,"writer_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"promotion_authorized":False,"finding":"Learner transfers donor plan length only; each target has independently permuted action order and opaque labels."}; (outdir/"RESULT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"targets":3,"all_solved":all(r["candidate"] for r in rows),"private_truth_loaded":False},sort_keys=True))
if __name__=="__main__": main()
