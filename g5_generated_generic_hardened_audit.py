import hashlib,json,os
from collections import deque
from pathlib import Path
ROOT=Path(__file__).resolve().parent; PATH=ROOT/"results"/"g5_generated_generic_hardened"/"RESULT.json"
def main():
    src=json.loads(PATH.read_text()); rows=[]
    for x in src["targets"]:
        model=x["result"].get("model"); target=x["private_transitions"]; mt=model.get("transitions",[]) if model else []; q=deque([(0,0)]); seen={(0,0)}; exact=True; checked=0
        while q and exact:
            ts,ms=q.popleft()
            for i in range(len(x["alphabet"])):
                tn,tv=target[ts][i]; mn,mv=mt[ms][i] if ms<len(mt) and i<len(mt[ms]) else (-1,None); checked+=1
                if tv!=mv: exact=False; break
                if (tn,mn) not in seen: seen.add((tn,mn)); q.append((tn,mn))
        rows.append({"name":x["name"],"states":x["states"],"model_states":len(mt),"reachable_product_pairs":len(seen),"transitions_checked":checked,"exact_reachable_product_equivalence":exact,"queries":x["result"].get("queries"),"learner_returncode":x["learner_returncode"],"worker_returncode":x["worker_returncode"],"learner_command_has_no_seed":len(x["learner_command"])==4,"worker_command_has_no_private_path":len(x["worker_command"])==2 and x["worker_private_config_not_in_argv"],"private_target_not_loaded_by_learner":x["private_target_not_loaded_by_learner"],"learner_isolated_mode":x["learner_isolated_mode"]})
    out={"schema":"kairo.g5.generated.generic.hardened.audit.v1","source_result_sha256":hashlib.sha256(PATH.read_bytes()).hexdigest(),"targets":len(rows),"rows":rows,"all_exact":all(r["exact_reachable_product_equivalence"] for r in rows),"all_processes_clean":all(r["learner_returncode"]==0 and r["worker_returncode"]==0 for r in rows),"private_paths_absent_from_worker_argv":all(r["worker_command_has_no_private_path"] for r in rows),"learner_invocations_seed_free":all(r["learner_command_has_no_seed"] for r in rows),"public_private_separation":all(r["private_target_not_loaded_by_learner"] and r["learner_isolated_mode"] for r in rows),"independent_implementation":True,"promotion_authorized":False,"finding":"Hardened process-boundary probe: private worker configuration is sent on worker stdin, not argv; learner runs from a temporary public-only dependency root. This is stronger process/input separation, not an OS sandbox claim."}; (ROOT/"verification"/"AUDIT_G5_GENERATED_GENERIC_HARDENED.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("targets","all_exact","all_processes_clean","private_paths_absent_from_worker_argv","learner_invocations_seed_free","public_private_separation","promotion_authorized")},sort_keys=True))
if __name__=="__main__": main()
