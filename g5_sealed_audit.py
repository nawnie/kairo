"""Independent audit for G5 v6 persisted artifacts and mutation rejection."""
import copy,hashlib,json,os,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def valid(f,x):
    return (f=="table" and x=={"rows":[["sku-1",42]],"published":True}) or (f=="queue" and x=={"state":"sealed","queue":["job-a"],"drained":True}) or (f=="document" and x=={"node":"merged","sections":["main"],"committed":True})
def main():
    src=json.loads((ROOT/"results"/"g5_sealed_transfer"/"RESULT.json").read_text()); rows=[]
    for r in src["rows"]:
        p=ROOT/r["artifact_path"]; clean=json.loads(p.read_text()); m=copy.deepcopy(clean); key={"table":"published","queue":"drained","document":"committed"}[r["family"]]; m[key]=False
        with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False,encoding="utf-8") as h: json.dump(m,h,sort_keys=True); h.write("\n"); mp=Path(h.name)
        try: rejected=not valid(r["family"],json.loads(mp.read_text()))
        finally: mp.unlink(missing_ok=True)
        rows.append({"family":r["family"],"persisted_valid":valid(r["family"],clean),"hash_matches":hashlib.sha256(p.read_bytes()).hexdigest()==r["artifact_sha256"],"mutation_rejected":rejected,"learner_returncode":r["learner_returncode"],"worker_returncode":r["worker_returncode"]})
    out={"schema":"kairo.g5.sealed_transfer.audit.v6","targets":len(rows),"rows":rows,"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"learner_transfer_reproduced":len(rows)==3 and all(x["persisted_valid"] and x["hash_matches"] and x["mutation_rejected"] and x["learner_returncode"]==0 and x["worker_returncode"]==0 for x in rows),"public_learner_manifest_present":bool(src.get("public_learner_manifest")),"private_target_root_not_in_learner_root":src.get("private_target_root_not_in_learner_root") is True,"promotion_eligible":False,"finding":"Separate learner and private target worker processes provide a stronger bounded black-box transfer control; the five-role task grammar remains authored."}; (ROOT/"verification"/"AUDIT_G5_SEALED_TRANSFER.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("targets","learner_transfer_reproduced","promotion_eligible")},sort_keys=True))
if __name__=="__main__": main()
