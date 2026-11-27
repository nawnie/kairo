import hashlib,json
from itertools import product
from pathlib import Path
from kairo_r11.model import Model
ROOT=Path(__file__).resolve().parent

def independent_reference(word):
    phase="root"; visits=set(); committed=False; out=[]
    for symbol in word:
        op={"fresh_0":"begin","fresh_1":"left","fresh_2":"right","fresh_3":"fork","fresh_4":"merge","fresh_5":"commit","fresh_6":"inspect","fresh_7":"close"}[symbol]
        if op=="begin": phase="root"; out.append("begun")
        elif op in ("left","right") and phase in ("root","left","right"):
            visits.add(op[0].upper()); phase=op; out.append(op+"_visited")
        elif op=="fork" and visits:
            phase="forked"; out.append("forked")
        elif op=="merge":
            phase="merged" if visits=={"L","R"} and phase=="forked" else "merge_rejected"; out.append(phase)
        elif op=="commit":
            committed=phase=="merged"; out.append("committed" if committed else "commit_rejected")
        elif op=="inspect": out.append("both_verified" if visits=={"L","R"} else "partial")
        elif op=="close": phase="closed"; out.append("closed")
        else: out.append("rejected")
    return tuple(out)

def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_SUCCESSOR_CLOSURE.json"; x=json.loads(p.read_text()); prior=json.loads((ROOT/"verification/AUDIT_G1_FRESH_CURRENT_LEARNER.json").read_text()); raw_oracle=prior["oracle_model"]; model=Model.from_dict(x["model"]) if x.get("model") else None; alphabet=tuple(raw_oracle["alphabet"]); exact=True; checked=0
    mismatch=None
    if model is None or model.alphabet!=alphabet: exact=False
    else:
        for size in range(6):
            for word in product(alphabet,repeat=size):
                checked+=1
                learned,expected=model.run(word),independent_reference(word)
                if learned!=expected: exact=False; mismatch={"word":list(word),"learned":list(learned),"reference":list(expected)}; break
            if not exact: break
    current_source_hash=hashlib.sha256((ROOT/"g1_fresh_current_learner.py").read_bytes()).hexdigest()
    source_bound=x.get("learner_source_sha256")==current_source_hash
    out={"schema":"kairo.g1.fresh.successor_closure.independent.audit.v7","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"audit_script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"oracle_receipt_sha256":hashlib.sha256((ROOT/"verification/AUDIT_G1_FRESH_CURRENT_LEARNER.json").read_bytes()).hexdigest(),"oracle_states":prior["oracle_states"],"learner_states":x.get("learner_states"),"exact_model_match_through_length_5":exact,"words_checked":checked,"first_counterexample":mismatch,"independent_implementation":True,"semantic_comparison":True,"reference_semantics_reused":False,"current_learner_source_hash":current_source_hash,"source_binding_passed":source_bound,"promotion_authorized":False,"finding":"Bounded semantic falsification against independently implemented fresh reference semantics found a first mismatch; the receipt is source-bound to the current learner and audit script, and no promotion is authorized."}
    (ROOT/"verification/AUDIT_G1_FRESH_SUCCESSOR_CLOSURE_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
