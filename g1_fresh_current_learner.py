"""Run the current observation-table learner on the fresh G1 family."""
from __future__ import annotations
import hashlib,json
from pathlib import Path
from kairo_r11.learn import Learner
from kairo_r24.backend import explore
ROOT=Path(__file__).resolve().parent
class TwoBranch:
    def __init__(self,case): self.bindings=case["bindings"]; self.state="root"; self.visits=[]; self.committed=False
    def reset(self): self.state="root"; self.visits=[]; self.committed=False
    def close(self): pass
    def snapshot(self): return {"state":self.state,"visits":self.visits,"committed":self.committed}
    def step(self,a):
        op=self.bindings[a]
        if op=="begin": self.state="root"; return "begun"
        if op in ("left","right") and self.state in ("root","left","right"):
            if op[0].upper() not in self.visits: self.visits.append(op[0].upper())
            self.state=op; return f"{op}_visited"
        if op=="fork" and self.visits: self.state="forked"; return "forked"
        if op=="merge": self.state="merged" if set(self.visits)=={"L","R"} and self.state=="forked" else "merge_rejected"; return self.state
        if op=="commit": self.committed=self.state=="merged"; return "committed" if self.committed else "commit_rejected"
        if op=="inspect": return "both_verified" if set(self.visits)=={"L","R"} else "partial"
        if op=="close": self.state="closed"; return "closed"
        return "rejected"
def main():
    ops=("begin","left","right","fork","merge","commit","inspect","close"); case={"id":"G1_FRESH_BOTH_BRANCHES","bindings":{f"fresh_{i}":ops[i] for i in range(8)}}
    protocol=json.loads((ROOT/"datasets/r93/PROTOCOL.json").read_text()); protocol["learning"].update({"initial_suffix_depth":1,"round_budget":12,"middle_depth":2,"max_middle_depth":2})
    target=TwoBranch(case); queries=[]
    def ask(word): target.reset(); out=[target.step(a) for a in word]; queries.append(list(word)); return out
    learner=Learner(sorted(case["bindings"]),ask,protocol["learning"]); result=learner.run(); oracle=explore(TwoBranch(case),256)["model"]
    result.update({"schema":"kairo.g1.fresh.current_learner.v1","case":case["id"],"queries_recorded":len(queries),"oracle_states":len(oracle["transitions"]),"oracle_model":oracle,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"promotion_authorized":False,"exact_equivalence_not_claimed":True})
    (ROOT/"verification/AUDIT_G1_FRESH_CURRENT_LEARNER.json").write_text(json.dumps(result,indent=2)+"\n"); print(json.dumps({k:result[k] for k in ("status","queries","queries_recorded","oracle_states","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
