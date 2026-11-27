import hashlib,json
from collections import deque
from pathlib import Path
from kairo_r11.model import Model
ROOT=Path(__file__).resolve().parent
def transition(task,state,symbol):
    mode,odd,closed=state
    if task=="toggle":
        if symbol=="t0": return ("armed",odd,closed),"armed"
        if symbol=="t1" and mode=="armed": return (mode,not odd,closed),"toggled"
        if symbol=="t2": return (mode,odd,closed),"accepted" if mode=="armed" and odd else "rejected"
        if symbol=="t3": return ("idle",False,False),"reset"
    else:
        if symbol=="g0": return ("open",odd,False),"opened"
        if symbol=="g1" and mode=="open": return (mode,odd,True),"closed"
        if symbol=="g2": return (mode,odd,closed),"accepted" if closed else "rejected"
        if symbol=="g3": return ("idle",False,False),"reset"
    return (mode,odd,closed),"ignored"
def main():
    source=json.loads((ROOT/"verification/AUDIT_G5_STATEFUL_NONPREFIX.json").read_text()); audits=[]
    for row in source["rows"]:
        model=Model.from_dict(row["result"]["model"]); task=row["task"]; start=("idle",False,False); q=deque([(start,0)]); seen={(start,0)}; checked=0; mismatch=None
        while q:
            ref,learned=q.popleft()
            for i,s in enumerate(row["alphabet"]):
                nr,out=transition(task,ref,s); nl,lo=model.transitions[learned][i]; checked+=1
                if out!=lo: mismatch={"symbol":s,"learned":lo,"reference":out}; q.clear(); break
                pair=(nr,nl)
                if pair not in seen: seen.add(pair); q.append(pair)
            if mismatch: break
        audits.append({"task":task,"model_states":len(model.transitions),"reachable_product_pairs":len(seen),"transitions_checked":checked,"exact_reachable_product_equivalence":mismatch is None,"counterexample":mismatch})
    out={"schema":"kairo.g5.stateful_nonprefix.independent.audit.v1","source_receipt_sha256":hashlib.sha256((ROOT/"verification/AUDIT_G5_STATEFUL_NONPREFIX.json").read_bytes()).hexdigest(),"audit_script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"rows":audits,"all_exact":all(x["exact_reachable_product_equivalence"] for x in audits),"independent_implementation":True,"promotion_authorized":False,"finding":"Exhaustive product audit of generic learner models against independently implemented stateful non-prefix semantics."}; (ROOT/"verification/AUDIT_G5_STATEFUL_NONPREFIX_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
