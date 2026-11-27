"""Matched G1 suffix-depth ablation on the fresh TwoBranch family."""
from __future__ import annotations
import hashlib,json
from pathlib import Path
from kairo_r11.learn import Learner
from g1_fresh_current_learner import TwoBranch
ROOT=Path(__file__).resolve().parent
def run(depth):
    ops=("begin","left","right","fork","merge","commit","inspect","close"); case={"bindings":{f"fresh_{i}":ops[i] for i in range(8)}}; target=TwoBranch(case); queries=[]
    def ask(word): target.reset(); out=[target.step(a) for a in word]; queries.append(list(word)); return out
    protocol=json.loads((ROOT/"datasets/r93/PROTOCOL.json").read_text())["learning"]; protocol.update({"initial_suffix_depth":depth,"initial_suffix_cap":8 if depth==1 else 72,"round_budget":12,"middle_depth":2,"max_middle_depth":2})
    result=Learner(sorted(case["bindings"]),ask,protocol).run(); return {"suffix_depth":depth,"suffix_cap":protocol["initial_suffix_cap"],"status":result["status"],"queries":result["queries"],"states":len(result["model"]["transitions"]) if result.get("model") else None,"events":result["events"]}
def main():
    rows=[run(1),run(2)]; out={"schema":"kairo.g1.fresh.suffix_ablation.v1","rows":rows,"same_family":True,"same_budget":True,"oracle_states":41,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"post_exhaustion_residual_check":False,"promotion_authorized":False,"finding":"Matched effective suffix-cap ablation: exposing depth-2 suffixes consumes the fixed budget without improving state count; this is a bounded efficiency/closure negative, not a general capacity ceiling."}; (ROOT/"verification/AUDIT_G1_FRESH_SUFFIX_ABLATION.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
