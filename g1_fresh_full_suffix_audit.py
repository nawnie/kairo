import hashlib,json
from itertools import product
from pathlib import Path
from kairo_r11.model import Model
ROOT=Path(__file__).resolve().parent
def reference(word):
    phase="root"; visits=set(); out=[]
    for symbol in word:
        op={"fresh_0":"begin","fresh_1":"left","fresh_2":"right","fresh_3":"fork","fresh_4":"merge","fresh_5":"commit","fresh_6":"inspect","fresh_7":"close"}[symbol]
        if op=="begin": phase="root"; out.append("begun")
        elif op in ("left","right") and phase in ("root","left","right"): visits.add(op[0].upper()); phase=op; out.append(op+"_visited")
        elif op=="fork" and visits: phase="forked"; out.append("forked")
        elif op=="merge": phase="merged" if visits=={"L","R"} and phase=="forked" else "merge_rejected"; out.append(phase)
        elif op=="commit": out.append("committed" if phase=="merged" else "commit_rejected")
        elif op=="inspect": out.append("both_verified" if visits=={"L","R"} else "partial")
        elif op=="close": phase="closed"; out.append("closed")
        else: out.append("rejected")
    return tuple(out)
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_FULL_SUFFIX.json"; x=json.loads(p.read_text()); model=Model.from_dict(x["model"]) if x.get("model") else None; exact=True; checked=0; mismatch=None
    if model is None: exact=False
    else:
        for n in range(6):
            for word in product(model.alphabet,repeat=n):
                checked+=1; learned,expected=model.run(word),reference(word)
                if learned!=expected: exact=False; mismatch={"word":list(word),"learned":list(learned),"reference":list(expected)}; break
            if not exact: break
    current=hashlib.sha256((ROOT/"g1_fresh_current_learner.py").read_bytes()).hexdigest(); audit_hash=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    out={"schema":"kairo.g1.fresh.full_suffix_refinement.independent.audit.v2","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"audit_script_sha256":audit_hash,"learner_states":x.get("learner_states"),"exact_model_match_through_length_5":exact if model is not None else None,"words_checked":checked,"first_counterexample":mismatch,"independent_implementation":True,"semantic_comparison":model is not None,"semantic_comparison_performed":model is not None and checked>0,"learner_source_hash":x.get("learner_source_sha256"),"current_learner_source_hash":current,"source_binding_passed":x.get("learner_source_sha256")==current,"promotion_authorized":False,"finding":"Fixed-budget audit of systematic suffix expansion; no semantic comparison is claimed when budget exhaustion prevents model construction."}
    (ROOT/"verification/AUDIT_G1_FRESH_FULL_SUFFIX_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
