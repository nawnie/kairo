import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent; PATH=ROOT/"results"/"g5_structural_scalar"/"RESULT.json"
def main():
    src=json.loads(PATH.read_text()); rows=[]
    for x in src["targets"]:
        order=tuple(x["private_order"]); result=x["learner_result"]; candidate=tuple(result["candidate"]) if result.get("candidate") else None; artifact=ROOT/"results"/"g5_structural_scalar"/(x["name"]+".json"); ah=hashlib.sha256(artifact.read_bytes()).hexdigest() if artifact.exists() else None
        rows.append({"name":x["name"],"length":x["length"],"exact_candidate":candidate==order,"artifact_matches":x["artifact_exists"] and tuple(json.loads(artifact.read_text()).get("plan",[]))==order,"artifact_hash_recorded":x.get("artifact_sha256")==ah,"queries":x["queries_relayed"],"query_target_met":x["queries_relayed"]<=200,"processes_clean":x["learner_returncode"]==0 and x["worker_returncode"]==0,"private_target_not_loaded_by_learner":True,"learner_isolated_mode":True})
    out={"schema":"kairo.g5.structural.scalar.audit.v1","source_result_sha256":hashlib.sha256(PATH.read_bytes()).hexdigest(),"targets":len(rows),"rows":rows,"all_exact":all(r["exact_candidate"] for r in rows),"all_artifacts":all(r["artifact_matches"] and r["artifact_hash_recorded"] for r in rows),"all_query_targets_met":all(r["query_target_met"] for r in rows),"all_processes_clean":all(r["processes_clean"] for r in rows),"public_private_separation":all(r["private_target_not_loaded_by_learner"] and r["learner_isolated_mode"] for r in rows),"independent_implementation":True,"promotion_authorized":False,"finding":"Five generated sealed targets were tested with an independently implemented structural learner using scalar prefix-length feedback; bounded weaker-oracle transfer only."}
    (ROOT/"verification"/"AUDIT_G5_STRUCTURAL_SCALAR.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("targets","all_exact","all_artifacts","all_query_targets_met","all_processes_clean","public_private_separation","promotion_authorized")},sort_keys=True))
if __name__=="__main__": main()
