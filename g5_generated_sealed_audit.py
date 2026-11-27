import copy,hashlib,json,tempfile,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g5_generated_sealed"
def valid_artifact(x, grammar, plan_length):
    return x.get("grammar")==grammar and x.get("completed") is True and isinstance(x.get("plan"),list) and len(x["plan"])==plan_length and len(set(x["plan"]))==plan_length
def main():
    src=json.loads((OUT/"RESULT.json").read_text()); rows=[]
    for r in src["rows"]:
        p=ROOT/r["artifact_path"]; clean=json.loads(p.read_text()); bad=copy.deepcopy(clean); bad["completed"]=False
        with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False) as h: json.dump(bad,h,sort_keys=True); h.write("\n"); tmp=Path(h.name)
        try: mutation_rejected=not valid_artifact(json.loads(tmp.read_text()),r["grammar"],r["plan_length"])
        finally: tmp.unlink(missing_ok=True)
        rows.append({"grammar":r["grammar"],"plan_length":r["plan_length"],"persisted_valid":valid_artifact(clean,r["grammar"],r["plan_length"]),"hash_matches":hashlib.sha256(p.read_bytes()).hexdigest()==r["artifact_sha256"],"mutation_rejected":mutation_rejected,"learner_returncode":r["learner_returncode"],"worker_returncode":r["worker_returncode"]})
    out={"schema":"kairo.g5.generated.sealed.audit.v1","targets":len(rows),"rows":rows,"plan_lengths":sorted(x["plan_length"] for x in rows),"public_private_separation":src.get("public_root_separate") is True,"learner_transfer_reproduced":len(rows)==4 and sorted(x["plan_length"] for x in rows)==[3,4,5,6] and all(x["persisted_valid"] and x["hash_matches"] and x["mutation_rejected"] and x["learner_returncode"]==0 and x["worker_returncode"]==0 for x in rows),"promotion_eligible":False,"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"finding":"Generated sealed task grammars and variable plan lengths pass bounded black-box transfer; this does not close unrestricted structural generalization."}
    (ROOT/"verification"/"AUDIT_G5_GENERATED_SEALED.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("targets","plan_lengths","public_private_separation","learner_transfer_reproduced","promotion_eligible")},sort_keys=True))
if __name__=="__main__":main()
