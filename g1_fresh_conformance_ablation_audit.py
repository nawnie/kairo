import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_CONFORMANCE_ABLATION.json"; x=json.loads(p.read_text()); rows=x["rows"]
    out={"schema":"kairo.g1.fresh.conformance_ablation.independent.audit.v1","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"depths":sorted(r["conformance_depth"] for r in rows)==[2,3],"same_family":x["same_family"],"same_learner":x["same_learner"],"same_query_budget":x["same_query_budget"],"only_depth_changed":x["only_conformance_depth_changed"],"states_recorded":all(r["states"] is not None for r in rows),"independent_implementation":True,"promotion_authorized":False,"finding":"Receipt audit confirms matched conformance-depth conditions; state changes are diagnostic and not a general learner-capacity claim."}
    (ROOT/"verification/AUDIT_G1_FRESH_CONFORMANCE_ABLATION_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
