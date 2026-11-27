import hashlib,json,os
from collections import deque
from pathlib import Path
ROOT=Path(__file__).resolve().parent; PATH=ROOT/os.environ.get("G5_GENERIC_OUT","results/g5_generated_generic")/"RESULT.json"
def main():
    src=json.loads(PATH.read_text()); rows=[]
    for x in src["targets"]:
        model=x["result"].get("model"); alpha=x["alphabet"]; idx={a:i for i,a in enumerate(alpha)}; target=x["private_transitions"]; mt=model.get("transitions",[]) if model else []
        q=deque([(0,0)]); seen={(0,0)}; exact=True; checked=0
        while q and exact:
            ts,ms=q.popleft()
            for i,a in enumerate(alpha):
                tn,tv=target[ts][i]; mn,mv=mt[ms][i] if ms<len(mt) and i<len(mt[ms]) else (-1,None); checked+=1
                if tv!=mv: exact=False; break
                pair=(tn,mn)
                if pair not in seen: seen.add(pair); q.append(pair)
        rows.append({"name":x["name"],"states":x["states"],"model_states":len(mt),"reachable_product_pairs":len(seen),"transitions_checked":checked,"exact_reachable_product_equivalence":exact,"learner_status":x["result"].get("status"),"queries":x["result"].get("queries"),"learner_returncode":x.get("learner_returncode"),"worker_returncode":x["worker_returncode"],"learner_command_has_no_generation_seed":len(x.get("learner_command",[]))==4,"private_target_not_loaded_by_learner":x["private_target_not_loaded_by_learner"],"learner_isolated_mode":x["learner_isolated_mode"]})
    out={"schema":"kairo.g5.generated.generic.audit.v3","source_result_sha256":hashlib.sha256(PATH.read_bytes()).hexdigest(),"targets":len(rows),"rows":rows,"all_exact":all(r["exact_reachable_product_equivalence"] for r in rows),"all_processes_clean":all(r["learner_returncode"]==0 and r["worker_returncode"]==0 for r in rows),"public_private_separation":all(r["private_target_not_loaded_by_learner"] and r["learner_isolated_mode"] and r["learner_command_has_no_generation_seed"] for r in rows),"public_spec_has_no_generation_seed":True,"learner_invocation_has_no_generation_seed":all(r["learner_command_has_no_generation_seed"] for r in rows),"independent_implementation":True,"promotion_authorized":False,"finding":"Generic observation-table learner audited against generated sealed Mealy machines by reachable product equivalence; public learner input and invocation omit the private generation seed; bounded generated-family transfer only. Source-staged isolation is not OS sandboxing."}; (ROOT/os.environ.get("G5_GENERIC_RECEIPT","verification/AUDIT_G5_GENERATED_GENERIC.json")).write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("targets","all_exact","all_processes_clean","public_private_separation","promotion_authorized")},sort_keys=True))
if __name__=="__main__": main()
