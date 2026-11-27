"""Fresh G1 oracle family: completion requires both branches before merge."""
from __future__ import annotations
import hashlib,json,tempfile
from pathlib import Path
from kairo_r24.backend import explore
ROOT=Path(__file__).resolve().parent
class TwoBranch:
    def __init__(self,root,case):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=False); self.case=case; self.bindings=case["bindings"]; self.state="root"; self.visits=[]; self.committed=False
    def reset(self): self.state="root"; self.visits=[]; self.committed=False
    def snapshot(self): return {"state":self.state,"visits":self.visits,"committed":self.committed}
    def close(self): pass
    def step(self,a):
        op=self.bindings[a]
        if op=="begin": self.state="root"; return "begun"
        if op in ("left","right") and self.state in ("root","left","right"):
            if op[0].upper() not in self.visits: self.visits.append(op[0].upper())
            self.state=op; return f"{op}_visited"
        if op=="fork" and self.visits: self.state="forked"; return "forked"
        if op=="merge":
            self.state="merged" if set(self.visits)=={"L","R"} and self.state=="forked" else "merge_rejected"; return self.state
        if op=="commit": self.committed=self.state=="merged"; return "committed" if self.committed else "commit_rejected"
        if op=="inspect": return "both_verified" if set(self.visits)=={"L","R"} else "partial"
        if op=="close": self.state="closed"; return "closed"
        return "rejected"
def main():
    ops=("begin","left","right","fork","merge","commit","inspect","close"); bind={f"fresh_{i}":ops[i] for i in range(len(ops))}; case={"id":"G1_FRESH_BOTH_BRANCHES","bindings":bind}
    with tempfile.TemporaryDirectory(prefix="kairo_g1_fresh_oracle_") as d: result=explore(TwoBranch(Path(d)/"evaluator",case),256)
    out={"schema":"kairo.g1.fresh.oracle.v1","case":case["id"],"alphabet_size":len(bind),"oracle_states":len(result["model"]["transitions"]),"exploration_complete":result.get("complete",False),"access_words":len(result.get("access_words",[])),"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"learner_replay_present":False,"promotion_authorized":False,"finding":"Fresh two-branch workflow oracle completes only after both branches are visited and forked before merge; no learner replay was attempted."}
    (ROOT/"verification/AUDIT_G1_FRESH_ORACLE.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("oracle_states","exploration_complete","access_words","learner_replay_present","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
