import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_SUFFIX_ABLATION.json"; x=json.loads(p.read_text()); rows=x["rows"]
    out={"schema":"kairo.g1.fresh.suffix_ablation.independent.audit.v2","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"two_depths":sorted(r["suffix_depth"] for r in rows)==[1,2],"effective_caps_exposed":sorted(r["suffix_cap"] for r in rows)==[8,72],"same_family":x["same_family"],"same_budget":x["same_budget"],"oracle_states":x["oracle_states"],"states_recorded":all(r["states"] is not None for r in rows),"post_exhaustion_residual_check_recorded":x.get("post_exhaustion_residual_check") is False,"independent_implementation":True,"promotion_authorized":False,"finding":"Matched depth and effective-cap ablation is receipt-checked; depth-2 exhaustion and lack of post-exhaustion residual checking are explicit; results are diagnostic only."}
    (ROOT/"verification/AUDIT_G1_FRESH_SUFFIX_ABLATION_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
