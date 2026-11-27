"""Matched G1 conformance-depth ablation on the fresh TwoBranch family."""
from __future__ import annotations
import hashlib,json
from pathlib import Path
from kairo_r11.learn import Learner
from g1_fresh_current_learner import TwoBranch
ROOT=Path(__file__).resolve().parent
def run(depth):
    ops=("begin","left","right","fork","merge","commit","inspect","close"); case={"bindings":{f"fresh_{i}":ops[i] for i in range(8)}}; target=TwoBranch(case)
    def ask(word): target.reset(); return [target.step(a) for a in word]
    protocol=json.loads((ROOT/"datasets/r93/PROTOCOL.json").read_text())["learning"]; protocol.update({"query_budget":50000,"symbol_budget":1500000,"initial_suffix_depth":1,"initial_suffix_cap":8,"round_budget":12,"middle_depth":depth,"max_middle_depth":depth})
    result=Learner(sorted(case["bindings"]),ask,protocol).run(); return {"conformance_depth":depth,"status":result["status"],"queries":result["queries"],"states":len(result["model"]["transitions"]) if result.get("model") else None,"events":result["events"]}
def main():
    rows=[run(2),run(3)]; out={"schema":"kairo.g1.fresh.conformance_ablation.v1","rows":rows,"same_family":True,"same_learner":True,"same_query_budget":True,"only_conformance_depth_changed":True,"oracle_states":41,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"promotion_authorized":False,"finding":"Matched conformance-depth ablation tests whether deeper bounded probes resolve the fresh closure negative; results remain diagnostic."}; (ROOT/"verification/AUDIT_G1_FRESH_CONFORMANCE_ABLATION.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"rows":rows,"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
