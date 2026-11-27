import hashlib,json
from collections import deque
from pathlib import Path
from kairo_r11.model import Model
ROOT=Path(__file__).resolve().parent
ALPHABET=tuple(f"fresh_{i}" for i in range(8))
def step(state,symbol):
    phase,visits,committed=state; op=("begin","alpha","beta","gamma","combine","commit","inspect","close")[int(symbol.rsplit("_",1)[1])]; visits=set(visits)
    if op=="begin": phase="root"; out="begun"
    elif op in ("alpha","beta","gamma") and phase in ("root","alpha","beta","gamma"): visits.add(op[0].upper()); phase=op; out=op+"_visited"
    elif op=="combine": phase="combined" if visits=={"A","B","G"} else "combine_rejected"; out=phase
    elif op=="commit": committed=phase=="combined"; out="committed" if committed else "commit_rejected"
    elif op=="inspect": out="all_verified" if visits=={"A","B","G"} else "partial"
    elif op=="close": phase="closed"; out="closed"
    else: out="rejected"
    return (phase,frozenset(visits),committed),out
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_TRIBRANCH.json"; x=json.loads(p.read_text()); model=Model.from_dict(x["model"]); start=("root",frozenset(),False); q=deque([(start,0,())]); seen={(start,0)}; checked=0; mismatch=None
    while q:
        ref,learned,word=q.popleft()
        for i,s in enumerate(ALPHABET):
            nr,ro=step(ref,s); nl,lo=model.transitions[learned][i]; checked+=1; w=word+(s,)
            if ro!=lo: mismatch={"word":list(w),"learned":lo,"reference":ro}; q.clear(); break
            pair=(nr,nl)
            if pair not in seen: seen.add(pair); q.append((nr,nl,w))
        if mismatch: break
    current_source=hashlib.sha256((ROOT/"g1_fresh_counterexample_suffix.py").read_bytes()).hexdigest(); current_protocol=hashlib.sha256((ROOT/"G1_FRESH_TRIBRANCH_PROTOCOL.md").read_bytes()).hexdigest()
    out={"schema":"kairo.g1.fresh.tribranch.independent.product.v2","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"audit_script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"case":x.get("case"),"producer_source_hash":x.get("source_sha256"),"current_producer_source_hash":current_source,"protocol_hash":x.get("protocol_sha256"),"current_protocol_hash":current_protocol,"source_binding_passed":x.get("source_sha256")==current_source and x.get("protocol_sha256")==current_protocol,"model_states":len(model.transitions),"reachable_product_pairs":len(seen),"product_transitions_checked":checked,"exact_reachable_product_equivalence":mismatch is None,"counterexample":mismatch,"independent_implementation":True,"promotion_authorized":False,"finding":"Exhaustive product audit for the held-out three-branch family."}
    (ROOT/"verification/AUDIT_G1_FRESH_TRIBRANCH_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
