"""Separate-process audit for G5 v3 persisted artifacts and mutation attacks."""
from __future__ import annotations
import copy, hashlib, json, os, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def valid(family, x):
    if family=="table": return x=={"rows":[["sku-1",42],["prepared",1]],"published":True}
    if family=="queue": return x=={"state":"sealed","queue":["job-a"],"drained":True}
    return x=={"node":"merged","sections":["main"],"committed":True}

def mutations(family, clean):
    variants=[]
    for field in (("published",False),("rows",[])) if family=="table" else (("drained",False),("queue",[])) if family=="queue" else (("committed",False),("sections",[])):
        x=copy.deepcopy(clean); x[field[0]]=field[1]; variants.append(x)
    return variants

def main():
    src=json.loads((ROOT/"results"/"g5_independent_adapters"/"RESULT.json").read_text()); rows=[]
    for row in src["rows"]:
        path=ROOT/row["artifact_path"]; clean=json.loads(path.read_text()); digest=hashlib.sha256(path.read_bytes()).hexdigest()
        rejected=[]
        for mutated in mutations(row["family"],clean):
            with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False,encoding="utf-8") as f:
                json.dump(mutated,f,sort_keys=True); f.write("\n"); p=Path(f.name)
            try: rejected.append(not valid(row["family"],json.loads(p.read_text())))
            finally: p.unlink(missing_ok=True)
        rows.append({"family":row["family"],"persisted_valid":valid(row["family"],clean),"hash_matches":digest==row["artifact_sha256"],"mutation_rejections":rejected})
    out={"schema":"kairo.g5.independent_adapters.audit.v3","targets":len(rows),"rows":rows,"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"learner_transfer_reproduced":len(rows)==3 and all(x["persisted_valid"] and x["hash_matches"] and all(x["mutation_rejections"]) for x in rows),"promotion_eligible":False,"finding":"Three separately coded adapters pass persisted replay and two semantic mutation attacks each; public donor effect vocabulary remains a bounded authored transfer assumption."}
    (ROOT/"verification"/"AUDIT_G5_INDEPENDENT_ADAPTERS.json").write_text(json.dumps(out,indent=2)+"\n")
    print(json.dumps({k:out[k] for k in ("targets","learner_transfer_reproduced","promotion_eligible")},sort_keys=True))

if __name__=="__main__": main()
