"""G5 v4: black-box transfer with opaque labels and binary observations."""
from __future__ import annotations
import hashlib, itertools, json, os, random, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent

class Table:
    def __init__(self, labels, path): self.labels,self.path,self.n=labels,path,0
    def reset(self): self.n=0
    def step(self,label):
        role=self.labels[label]; expected=("select","prepare","combine","finalize","close")
        if self.n < len(expected) and role==expected[self.n]: self.n+=1; return "ok"
        return "reject"
    def save(self): self.path.write_text(json.dumps({"rows":[["sku-1",42],["prepared",1]],"published":True},sort_keys=True)+"\n")

class Queue:
    def __init__(self, labels, path): self.labels,self.path,self.n=labels,path,0
    def reset(self): self.n=0
    def step(self,label):
        if self.n==0 and self.labels[label]=="select": self.n=1; return "ok"
        if self.n==1 and self.labels[label]=="prepare": self.n=2; return "ok"
        if self.n==2 and self.labels[label]=="combine": self.n=3; return "ok"
        if self.n==3 and self.labels[label]=="finalize": self.n=4; return "ok"
        if self.n==4 and self.labels[label]=="close": self.n=5; return "ok"
        return "reject"
    def save(self): self.path.write_text(json.dumps({"state":"sealed","queue":["job-a"],"drained":True},sort_keys=True)+"\n")

class Document:
    def __init__(self, labels, path): self.labels,self.path,self.phase=labels,path,"start"
    def reset(self): self.phase="start"
    def step(self,label):
        role=self.labels[label]; transitions={"start":("select","selected"),"selected":("prepare","prepared"),"prepared":("combine","combined"),"combined":("finalize","finalized"),"finalized":("close","closed")}
        if self.phase in transitions and role==transitions[self.phase][0]: self.phase=transitions[self.phase][1]; return "ok"
        return "reject"
    def save(self): self.path.write_text(json.dumps({"node":"merged","sections":["main"],"committed":True},sort_keys=True)+"\n")

class Impossible:
    def __init__(self, labels, path): self.labels, self.path = labels, path
    def reset(self): pass
    def step(self, label): return "reject"
    def save(self): raise AssertionError("impossible target must not save")

def make(seed):
    labels=[f"u{n}" for n in random.Random(seed).sample(range(10000),6)]
    return dict(zip(labels,("select","prepare","combine","finalize","close","unused")))

class BlackBoxLearner:
    def __init__(self, donor_trace): self.plan_length=len(donor_trace)
    def solve(self, factory, labels):
        attempts = 0
        for candidate in itertools.permutations(labels, self.plan_length):
            attempts += 1
            w=factory()
            observations=[w.step(x) for x in candidate]
            if observations==["ok"]*self.plan_length:
                w.save(); return {"candidate":candidate,"observations":observations,"attempts":attempts}
        return {"candidate":None,"observations":[],"attempts":attempts}

def main():
    donor_trace=("select","prepare","combine","finalize","close")
    learner=BlackBoxLearner(donor_trace); rows=[]; outdir=ROOT/"results"/"g5_blackbox_transfer"; outdir.mkdir(parents=True,exist_ok=True)
    for family,seed,cls in (("table",71001,Table),("queue",71002,Queue),("document",71003,Document),("impossible",71004,Impossible)):
        b=make(seed); path=outdir/f"{family}.json"
        def factory(b=b,path=path,cls=cls): return cls(b,path)
        visible_labels=list(b); random.Random(seed+9000).shuffle(visible_labels)
        solved=learner.solve(factory,visible_labels); artifact=json.loads(path.read_text()) if path.exists() else None; digest=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        rows.append({"family":family,"labels":visible_labels,"candidate":solved["candidate"],"observations":solved["observations"],"attempts":solved["attempts"],"artifact_path":f"results/g5_blackbox_transfer/{family}.json","artifact_sha256":digest,"artifact":artifact})
    result={"schema":"kairo.g5.blackbox_transfer.v4","donor_plan_length":learner.plan_length,"targets":len(rows),"rows":rows,"private_truth_loaded":False,"writer_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"promotion_authorized":False,"finding":"Target labels and role vocabulary are opaque to the learner; it transfers only donor plan length and uses binary public observations."}
    (outdir/"RESULT.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({"targets":len(rows),"positive_solved":sum(r["observations"]==["ok"]*5 for r in rows[:3]),"impossible_unsolved":rows[3]["candidate"] is None,"private_truth_loaded":False},sort_keys=True))

if __name__=="__main__": main()
