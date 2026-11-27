import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_CURRENT_LEARNER.json"; x=json.loads(p.read_text()); model=x.get("model"); oracle=x["oracle_model"]
    same=model is not None and model["alphabet"]==oracle["alphabet"] and model["transitions"]==oracle["transitions"]
    out={"schema":"kairo.g1.fresh.current_learner.independent.audit.v1","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"learner_ran":x.get("status") is not None,"model_present":model is not None,"oracle_states":x["oracle_states"],"learner_states":len(model["transitions"]) if model else None,"exact_model_match":same,"bounded_status":x.get("status"),"queries":x.get("queries"),"promotion_authorized":False,"independent_implementation":True,"finding":"Current observation-table learner ran on the fresh oracle family; independent structural comparison finds no exact model claim unless serialized models match."}
    (ROOT/"verification/AUDIT_G1_FRESH_CURRENT_LEARNER_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
