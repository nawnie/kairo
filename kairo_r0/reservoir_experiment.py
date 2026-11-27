import json, os, time
from pathlib import Path
from .reservoir import ReservoirReadout
from .temporal import TemporalReadout, delayed_pulse, parity, reversal, target_values, evaluate

SEEDS=(11,17,23,29,31); KINDS=('delayed','parity','reversal'); OUT=Path(__file__).resolve().parents[1]/'results'/'r0_reservoir'
def run(kind,seed,delay=7):
    factory={'delayed':delayed_pulse,'parity':parity,'reversal':reversal}
    train,meta=factory[kind](seed,240); test,tmeta=factory[kind](seed+10000,240)
    if kind=='delayed': meta=tmeta=delay
    if kind=='reversal': meta=tmeta=120
    yt=target_values(kind,train,meta); yv=target_values(kind,test,tmeta); warm=32
    base=TemporalReadout(1).fit(train,yt); fixed=TemporalReadout(3,True).fit(train,yt)
    t=time.perf_counter(); model=ReservoirReadout(seed=seed).fit(train,yt,warm); elapsed=time.perf_counter()-t
    pred=model.predict_sequence(test,warm); mae=sum(abs(a-b) for a,b in zip(pred,yv[warm:]))/len(pred)
    reload_model=ReservoirReadout.from_json(json.loads(json.dumps(model.to_json())))
    reload_pred=reload_model.predict_sequence(test,warm)
    return {'kind':kind,'seed':seed,'delay':delay,'base_mae':evaluate(base,test,yv,warm),'fixed_window_mae':evaluate(fixed,test,yv,warm),'reservoir_mae':mae,'reload_exact':pred==reload_pred,'cpu_seconds':elapsed,'parameters':model.size*model.size+model.size+len(model.weights[0]),'samples':len(train)-warm}
def main():
    rows=[run(k,s,d) for d in (7,11) for k in KINDS for s in SEEDS]
    OUT.mkdir(parents=True,exist_ok=True); (OUT/'SUMMARY.json').write_text(json.dumps({'rows':rows,'seeds':SEEDS,'kinds':KINDS,'unseen_delay':11},indent=2)+'\n')
    print(json.dumps({'rows':len(rows),'reload_exact':all(x['reload_exact'] for x in rows),'out':str(OUT/'SUMMARY.json')}))
if __name__=='__main__': main()

