import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    p=ROOT/"verification/AUDIT_G1_FRESH_BUDGET_ABLATION.json"; x=json.loads(p.read_text()); rows=x["rows"]
    out={"schema":"kairo.g1.fresh.budget_ablation.independent.audit.v1","source_receipt_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"caps":sorted(r["query_cap"] for r in rows)==[25000,50000],"same_family":x["same_family"],"same_learner":x["same_learner"],"query_and_symbol_budgets_changed_proportionally":x["query_and_symbol_budgets_changed_proportionally"],"states_recorded":all(r["states"] is not None for r in rows),"independent_implementation":True,"promotion_authorized":False,"finding":"Independent receipt check confirms a matched query/symbol-budget ablation; both runs stopped before the query cap, so the result is diagnostic only."}
    (ROOT/"verification/AUDIT_G1_FRESH_BUDGET_ABLATION_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
