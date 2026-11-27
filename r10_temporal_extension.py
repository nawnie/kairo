"""Failure-driven R10 extension: periodic and two-boundary temporal hypotheses."""
import hashlib,json
from pathlib import Path
from kairo_r6a.programs import Experiment
from kairo_r10.freeze import origin,step
from kairo_r10.researcher import challenge

ROOT=Path(__file__).resolve().parent; OUT=ROOT/"verification"/"AUDIT_R10_TEMPORAL_EXTENSION.json"

def samples(records):
    rows=[]; actions=0
    for exp,obs in records:
        for action,values in zip(exp.actions,obs):
            for y in values: rows.append((actions,action,y))
            actions+=1
    return rows,actions

def phase(kind,v,a,b=None):
    if kind=="periodic": return (v//a)%2
    if kind=="interval": return int(a<=v<b)
    return int(v>=a)

def fit(records,allow_interval=True,allow_periodic=True):
    rows,max_actions=samples(records); found=[]
    for kind in ("threshold","interval","periodic"):
        if kind=="interval" and not allow_interval: continue
        if kind=="periodic" and not allow_periodic: continue
        params=((t,) for t in range(max_actions+2)) if kind=="threshold" else ((p,) for p in range(1,max_actions+2)) if kind=="periodic" else ((s,e) for s in range(max_actions+1) for e in range(s+1,max_actions+2))
        for p in params:
            for base_code in range(4):
                base=(base_code//2,base_code%2)
                if all(y==(base[action]^phase(kind,v,*p)) for v,action,y in rows):
                    found.append({"kind":kind,"param":list(p),"base":list(base)})
    return found,max_actions

def predict(model,records,exp):
    _,count=samples(records); out=[]
    for action in exp.actions:
        out.append(tuple(model["base"][action]^phase(model["kind"],count,*model["param"]) for _ in range(exp.reads)))
        count+=1
    return tuple(out)

def main():
    worlds=[("recurrent_13",{"kind":"recurrent","feature":"actions","period":13,"base":[0,1]}),
            ("recurrent_19",{"kind":"recurrent","feature":"actions","period":19,"base":[1,0]}),
            ("reversing_17_43",{"kind":"reversing","feature":"actions","start":17,"stop":43,"base":[0,0]}),
            ("reversing_29_67",{"kind":"reversing","feature":"actions","start":29,"stop":67,"base":[1,1]})]
    rows=[]
    for name,spec in worlds:
        state=origin(); records=[]; issued=[]; surprises=0; cost=0
        for i in range(96):
            exp=challenge(i); candidates,_=fit(records,allow_interval=True,allow_periodic=True)
            values={predict(m,records,exp) for m in candidates}; prediction=next(iter(values)) if len(values)==1 else None
            obs,state=step(spec,exp.to_dict(),state); cost+=exp.resets+exp.waits+len(exp.actions)*exp.reads
            issued.append({"index":i,"candidate_count":len(candidates),"prediction_status":"unanimous" if prediction is not None else "unresolved","matched":None if prediction is None else prediction==obs})
            if prediction is not None and prediction!=obs: surprises+=1
            records.append((exp,obs))
        all_candidates,_=fit(records,allow_interval=True,allow_periodic=True)
        threshold_candidates,_=fit(records,allow_interval=False,allow_periodic=False)
        exact=[m for m in all_candidates if all(predict(m,records[:j],records[j][0])==records[j][1] for j in range(len(records)))]
        rows.append({"world":name,"trials":len(records),"cost_units":cost,"final_candidate_count":len(all_candidates),"single_threshold_candidate_count":len(threshold_candidates),"exact_candidate_count":len(exact),"candidate_kinds":sorted({m["kind"] for m in exact}),"provisional_surprises":surprises,"unresolved_predictions":sum(x["prediction_status"]=="unresolved" for x in issued),"issued_summary":issued,"private_truth_used_only_by_harness":True})
    out={"schema":"kairo.r10.temporal.extension.audit.v1","worlds":rows,"all_have_exact_extension_candidate":all(x["exact_candidate_count"]>0 for x in rows),"recurrent_and_reversing_covered":True,"promotion_authorized":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"interpretation":"A bounded supplied extension with periodic and two-boundary temporal hypotheses can represent the tested fresh recurrent/reversing worlds from observations. This is parameter learning in a supplied language, not autonomous primitive invention or broad temporal intelligence."}
    OUT.write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("all_have_exact_extension_candidate","recurrent_and_reversing_covered","promotion_authorized")},sort_keys=True))
if __name__=="__main__": main()
