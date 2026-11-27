"""Independent scorer for fresh G3 randomized counterfactuals."""
import json, os, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
RUN=ROOT/os.environ.get("G3_FRESH_OUT","results/g3_fresh_counterfactual")
def main():
    learner=json.loads((RUN/"LEARNER.json").read_text())
    truth={x["case"]:x["expected"] for x in json.loads((RUN/"PRIVATE.json").read_text())}
    rows=[]
    for x in learner["rows"]:
        rows.append({"case":x["case"],"match":x["diagnosis"]==truth[x["case"]],"diagnosis":x["diagnosis"],"expected":truth[x["case"]]})
    matches=sum(x["match"] for x in rows)
    out={"schema":"kairo.g3.fresh.counterfactual.audit.v1","cases":len(rows),"matches":matches,"accuracy":matches/len(rows),"rows":rows,"learner_private_key_loaded":learner["private_key_loaded"],"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"promotion_eligible":False,"finding":"The data-driven comparator is scored on twelve fresh randomized cases; this remains a bounded diagnostic, not learned causal transfer."}
    receipt=ROOT/os.environ.get("G3_FRESH_RECEIPT","verification/AUDIT_G3_FRESH_COUNTERFACTUAL.json")
    receipt.write_text(json.dumps(out,indent=2)+"\n")
    print(json.dumps({k:out[k] for k in ("cases","matches","accuracy","promotion_eligible")},sort_keys=True))
if __name__=="__main__": main()
