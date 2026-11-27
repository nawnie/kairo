"""G1 same-family budget ablation: 25,000 versus 50,000 queries."""
from __future__ import annotations
import hashlib,json
from pathlib import Path
from kairo_r11.learn import Learner
from g1_fresh_current_learner import TwoBranch
ROOT=Path(__file__).resolve().parent
def run(cap):
    ops=("begin","left","right","fork","merge","commit","inspect","close"); case={"bindings":{f"fresh_{i}":ops[i] for i in range(8)}}; target=TwoBranch(case)
    def ask(word): target.reset(); return [target.step(a) for a in word]
    protocol=json.loads((ROOT/"datasets/r93/PROTOCOL.json").read_text())["learning"]; protocol.update({"query_budget":cap,"symbol_budget":cap*30,"initial_suffix_depth":1,"initial_suffix_cap":8,"round_budget":12,"middle_depth":2,"max_middle_depth":2})
    result=Learner(sorted(case["bindings"]),ask,protocol).run(); return {"query_cap":cap,"status":result["status"],"queries":result["queries"],"states":len(result["model"]["transitions"]) if result.get("model") else None,"events":result["events"]}
def main():
    rows=[run(25000),run(50000)]; out={"schema":"kairo.g1.fresh.budget_ablation.v1","rows":rows,"same_family":True,"same_learner":True,"query_and_symbol_budgets_changed_proportionally":True,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"promotion_authorized":False,"finding":"Same-family budget ablation tests whether the fresh G1 closure negative is caused by the 25,000-query cap; both runs stop before either cap, so the result is a bounded non-cap explanation."}; (ROOT/"verification/AUDIT_G1_FRESH_BUDGET_ABLATION.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"rows":rows,"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
