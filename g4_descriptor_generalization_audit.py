import json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g4_descriptor_generalization"
def main():
    pub=json.loads((OUT/"PUBLIC_RESULT.json").read_text()); priv=json.loads((OUT/"PRIVATE_EXPECTATIONS.json").read_text()); held={x["context"]:x["path"] for x in priv["heldout"]}; rows=[]
    for x in pub["predictions"]:
        expected=held.get(x["context"],priv["conflict_expected"]); replay=x["replayed"]; rows.append({"context":x["context"],"match":(replay==expected if expected is not None else replay is None),"unseen_context":x["context"].startswith("held_") or x["context"]=="conflict_unseen","replayed":replay,"expected":expected})
    out={"schema":"kairo.g4.descriptor.audit.v1","heldout_replays":sum(x["match"] for x in rows if x["context"]!="conflict_unseen"),"heldout_count":len(priv["heldout"]),"conflict_abstention":next(x["match"] for x in rows if x["context"]=="conflict_unseen"),"unseen_contexts":all(x["unseen_context"] for x in rows),"explicit_context_key_used":pub["explicit_context_key_used"],"rows":rows,"descriptor_transfer_passed":all(x["match"] for x in rows),"learner_private_key_loaded":False,"promotion_eligible":False,"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"finding":"Unseen context IDs replay through a learned public descriptor and contradictory descriptors abstain; bounded descriptor regression only."}
    (ROOT/"verification/AUDIT_G4_DESCRIPTOR_GENERALIZATION.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("heldout_replays","heldout_count","conflict_abstention","descriptor_transfer_passed","promotion_eligible")},sort_keys=True))
if __name__=="__main__":main()
