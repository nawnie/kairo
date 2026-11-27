"""G5 bounded generic learner on stateful non-prefix targets."""
import hashlib,json
from pathlib import Path
from kairo_r11.learn import Learner
ROOT=Path(__file__).resolve().parent
TASKS={"toggle":("t0","t1","t2","t3"),"gate":("g0","g1","g2","g3")}
def target(task):
    state={"mode":"idle","odd":False,"closed":False}
    def reset(): state.update({"mode":"idle","odd":False,"closed":False})
    def step(symbol):
        if task=="toggle":
            if symbol=="t0": state["mode"]="armed"; return "armed"
            if symbol=="t1" and state["mode"]=="armed": state["odd"]=not state["odd"]; return "toggled"
            if symbol=="t2": return "accepted" if state["mode"]=="armed" and state["odd"] else "rejected"
            if symbol=="t3": reset(); return "reset"
        else:
            if symbol=="g0": state["mode"]="open"; state["closed"]=False; return "opened"
            if symbol=="g1" and state["mode"]=="open": state["closed"]=True; return "closed"
            if symbol=="g2": return "accepted" if state["closed"] else "rejected"
            if symbol=="g3": reset(); return "reset"
        return "ignored"
    return reset,step
def main():
    rows=[]
    for task,alphabet in TASKS.items():
        reset,step=target(task); protocol={"seed":7311,"query_budget":50000,"symbol_budget":1500000,"round_budget":10,"initial_suffix_depth":1,"initial_suffix_cap":4,"middle_depth":2,"max_middle_depth":2,"random_probes":0,"random_max_length":4}; queries=[]
        def ask(word):
            reset(); out=[step(a) for a in word]; queries.append(list(word)); return out
        result=Learner(alphabet,ask,protocol).run(); model=result.get("model"); rows.append({"task":task,"alphabet":list(alphabet),"result":result,"queries_recorded":len(queries),"model_sha256":hashlib.sha256(json.dumps(model,sort_keys=True).encode()).hexdigest() if model else None})
    out={"schema":"kairo.g5.stateful_nonprefix.v1","rows":rows,"private_target_model_loaded":False,"protocol":{"query_budget":50000,"symbol_budget":1500000},"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"promotion_authorized":False,"finding":"Generic observation-table learning on stateful non-prefix targets; no ordered-prefix assumption is used by acquisition."}; (ROOT/"verification/AUDIT_G5_STATEFUL_NONPREFIX.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"tasks":len(rows),"statuses":[r["result"]["status"] for r in rows],"states":[len(r["result"].get("model",{}).get("transitions",[])) if r["result"].get("model") else None for r in rows],"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
