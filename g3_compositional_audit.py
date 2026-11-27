"""Independent scorer and control-activity audit for G3 compositions."""
import json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent; RUN=ROOT/"results"/"g3_compositional_transfer"; BASE="competent_replay_reacquisition"
def main():
    d=json.loads((RUN/"PUBLIC_METRICS.json").read_text()); private=json.loads((RUN/"CAUSE_KEY.private.json").read_text()); key={x["case"]:set(x["causes"]) for x in private}; l=json.loads((RUN/"LEARNER_PUBLIC.json").read_text()); held=[x for x in d["rows"] if x["split"]=="heldout"]; rows=[]
    for p in l["predictions"]: rows.append({"case":p["case"],"match":set(p["diagnosis"])==key[p["case"]],"diagnosis":p["diagnosis"],"expected":sorted(key[p["case"]])})
    signatures=[x["binding_side_signature"] for x in private]; unique_binding_side_pairs=len(signatures)==len(set(signatures)); activity={c:sum(x["rows"][c]!=x["rows"][BASE] for x in d["rows"]) for c in ("growth_disabled","updater_disabled","random_memory_matched","transformation_reuse_disabled")}; matches=sum(x["match"] for x in rows); out={"schema":"kairo.g3.compositional.audit.v1","heldout_cases":len(rows),"matches":matches,"accuracy":matches/len(rows),"rows":rows,"control_changed_rows":activity,"all_controls_non_inert":all(v>0 for v in activity.values()),"unique_binding_side_pairs":unique_binding_side_pairs,"binding_side_pair_count":len(signatures),"learner_private_key_loaded":l.get("private_key_loaded"),"private_key_used_only_for_scoring":True,"promotion_eligible":False,"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]}}
    (ROOT/"verification"/"AUDIT_G3_COMPOSITIONAL.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("heldout_cases","matches","accuracy","control_changed_rows","all_controls_non_inert","promotion_eligible")},sort_keys=True))
if __name__=="__main__": main()
