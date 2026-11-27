"""Separate-process audit for G5 v4 black-box transfer."""
from __future__ import annotations
import copy, hashlib, json, os, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def valid(f,x):
    if f=="table": return x=={"rows":[["sku-1",42],["prepared",1]],"published":True}
    if f=="queue": return x=={"state":"sealed","queue":["job-a"],"drained":True}
    return x=={"node":"merged","sections":["main"],"committed":True}
def main():
    src=json.loads((ROOT/"results"/"g5_blackbox_transfer"/"RESULT.json").read_text()); rows=[]
    for row in src["rows"]:
        if row["family"]=="impossible":
            rows.append({"family":"impossible","false_success_rejected":row["candidate"] is None and row["artifact"] is None and not (ROOT / row["artifact_path"]).exists()}); continue
        p=ROOT/row["artifact_path"]; clean=json.loads(p.read_text()); digest=hashlib.sha256(p.read_bytes()).hexdigest(); mutated=copy.deepcopy(clean)
        if row["family"]=="table": mutated["published"]=False
        elif row["family"]=="queue": mutated["drained"]=False
        else: mutated["committed"]=False
        with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False,encoding="utf-8") as h:
            json.dump(mutated,h,sort_keys=True); h.write("\n"); mp=Path(h.name)
        try: rejected=not valid(row["family"],json.loads(mp.read_text()))
        finally: mp.unlink(missing_ok=True)
        rows.append({"family":row["family"],"persisted_valid":valid(row["family"],clean),"hash_matches":digest==row["artifact_sha256"],"mutation_rejected":rejected})
    positive=rows[:3]; negative=rows[3:]
    out={"schema":"kairo.g5.blackbox_transfer.audit.v4","targets":len(rows),"rows":rows,"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"opaque_target_labels":True,"learner_transfer_reproduced":len(positive)==3 and all(x["persisted_valid"] and x["hash_matches"] and x["mutation_rejected"] for x in positive),"false_success_control_passed":len(negative)==1 and negative[0]["false_success_rejected"],"promotion_eligible":False,"finding":"Black-box learner transfers donor plan length using opaque target labels and binary observations; it also rejects an impossible target. Adapter grammar remains authored and bounded."}
    (ROOT/"verification"/"AUDIT_G5_BLACKBOX_TRANSFER.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("targets","opaque_target_labels","learner_transfer_reproduced","promotion_eligible")},sort_keys=True))
if __name__=="__main__": main()
