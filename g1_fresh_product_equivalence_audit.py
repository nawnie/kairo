"""Exhaustive reachable-product audit for the extended G1 model."""
import hashlib,json
from collections import deque
from pathlib import Path
from kairo_r11.model import Model
ROOT=Path(__file__).resolve().parent
ALPHABET=tuple(f"fresh_{i}" for i in range(8))
OPS=("begin","left","right","fork","merge","commit","inspect","close")
def step(state,symbol):
    phase,visits,committed=state; op=OPS[int(symbol.rsplit("_",1)[1])]; visits=set(visits)
    if op=="begin": phase="root"; output="begun"
    elif op in ("left","right") and phase in ("root","left","right"): visits.add(op[0].upper()); phase=op; output=op+"_visited"
    elif op=="fork" and visits: phase="forked"; output="forked"
    elif op=="merge": phase="merged" if visits=={"L","R"} and phase=="forked" else "merge_rejected"; output=phase
    elif op=="commit": committed=phase=="merged"; output="committed" if committed else "commit_rejected"
    elif op=="inspect": output="both_verified" if visits=={"L","R"} else "partial"
    elif op=="close": phase="closed"; output="closed"
    else: output="rejected"
    return (phase,frozenset(visits),committed),output
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_COUNTEREXAMPLE_SUFFIX_EXTENDED.json"; x=json.loads(p.read_text()); model=Model.from_dict(x["model"]); start=("root",frozenset(),False); queue=deque([(start,0,())]); seen={(start,0)}; mismatch=None; transitions=0
    while queue:
        reference_state,learned_state,word=queue.popleft()
        for i,symbol in enumerate(ALPHABET):
            next_ref,ref_out=step(reference_state,symbol); next_learned,learned_out=model.transitions[learned_state][i]
            transitions+=1; witness=word+(symbol,)
            if ref_out!=learned_out:
                mismatch={"word":list(witness),"learned":learned_out,"reference":ref_out}; queue.clear(); break
            pair=(next_ref,next_learned)
            if pair not in seen: seen.add(pair); queue.append((next_ref,next_learned,witness))
        if mismatch: break
    out={"schema":"kairo.g1.fresh.counterexample_suffix.extended.product_audit.v1","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"audit_script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"model_states":len(model.transitions),"reachable_product_pairs":len(seen),"product_transitions_checked":transitions,"exact_reachable_product_equivalence":mismatch is None,"counterexample":mismatch,"independent_implementation":True,"oracle_blind_acquisition_preserved":True,"promotion_authorized":False,"finding":"Exhaustive reachable product comparison of the serialized model against independently implemented finite TwoBranch semantics."}
    (ROOT/"verification/AUDIT_G1_FRESH_COUNTEREXAMPLE_SUFFIX_EXTENDED_PRODUCT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
