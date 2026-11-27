import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent; source=json.loads((ROOT/"results"/"g3_combined"/"METRICS.json").read_text()); rows=source["rows"]; cases=sorted({r["case"] for r in rows}); controls=sorted({r["control"] for r in rows if r["control"]!="competent_replay_reacquisition"}); activity={}
for control in controls:
    changed=0
    for case in cases:
        base=next(r for r in rows if r["case"]==case and r["control"]=="competent_replay_reacquisition"); current=next(r for r in rows if r["case"]==case and r["control"]==control)
        if [(k,current[k]) for k in ("outputs","exact_behavior","output_transform_seen","observation_alias_seen","persistence_committed","commit_output_seen")] != [(k,base[k]) for k in ("outputs","exact_behavior","output_transform_seen","observation_alias_seen","persistence_committed","commit_output_seen")]: changed+=1
    activity[control]={"cases":len(cases),"changed_cases":changed,"inert":changed==0}
out={"schema":"kairo.g3.control_activity.independent.audit.v1","cases":len(cases),"controls":activity,"non_inert_controls":[c for c,v in activity.items() if not v["inert"]],"inert_controls":[c for c,v in activity.items() if v["inert"]],"source_sha256":hashlib.sha256((ROOT/"results"/"g3_combined"/"METRICS.json").read_bytes()).hexdigest(),"promotion_eligible":False,"finding":"Control activity audit for the combined G3 source; inert controls are excluded from causal interpretation."}; (ROOT/"verification/AUDIT_G3_CONTROL_ACTIVITY.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
