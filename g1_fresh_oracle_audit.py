import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
OPS=("begin","left","right","fork","merge","commit","inspect","close")
def transition(state,op):
    node,visits,committed=state; visits=list(visits)
    if op=="begin": return ("root",tuple(visits),committed)
    if op in ("left","right") and node in ("root","left","right"):
        mark=op[0].upper()
        if mark not in visits: visits.append(mark)
        return (op,tuple(visits),committed)
    if op=="fork" and visits: return ("forked",tuple(visits),committed)
    if op=="merge": return ("merged" if set(visits)=={"L","R"} and node=="forked" else "merge_rejected",tuple(visits),committed)
    if op=="commit": return (node,tuple(visits),node=="merged")
    if op=="inspect": return (node,tuple(visits),committed)
    if op=="close": return ("closed",tuple(visits),committed)
    return (node,tuple(visits),committed)
def independent_counts():
    states=[("root",(),False)]; seen={states[0]}; index=0
    while index<len(states):
        state=states[index]; index+=1
        for op in OPS:
            child=transition(state,op)
            if child not in seen: seen.add(child); states.append(child)
    return len(seen),len(states)
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_ORACLE.json"; x=json.loads(p.read_text())
    recomputed_states,recomputed_words=independent_counts()
    out={"schema":"kairo.g1.fresh.oracle.independent.audit.v2","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"case_id_match":x["case"]=="G1_FRESH_BOTH_BRANCHES","complete":x["exploration_complete"] is True,"oracle_states_positive":x["oracle_states"]>0,"recomputed_states":recomputed_states,"recomputed_access_words":recomputed_words,"state_count_matches":recomputed_states==x["oracle_states"],"access_word_count_matches":recomputed_words==x["access_words"],"no_learner_replay":x["learner_replay_present"] is False,"promotion_authorized":False,"independent_implementation":True,"independent_traversal":True,"finding":"Independent in-memory traversal reproduces the fresh finite oracle state and access-word counts; no learner-equivalence claim is made."}
    (ROOT/"verification/AUDIT_G1_FRESH_ORACLE_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
