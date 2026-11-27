from __future__ import annotations
import ctypes,json,subprocess,sys,time,tracemalloc
from ctypes import wintypes
from pathlib import Path
from .reservoir import ReservoirReadout

SEEDS=(11,17,23,29,31)
CONFIGS=(('delayed_3','delayed',3,3),('delayed_7','delayed',7,7),('parity_2_5','parity',(2,5),(2,5)),('parity_3_7','parity',(3,7),(3,7)),('reversal_mid','reversal',160,160),('unseen_delay','delayed',3,7))
class _Mem(ctypes.Structure):
    _fields_=[('cb',wintypes.DWORD),('pf',wintypes.DWORD),('peak',ctypes.c_size_t),('ws',ctypes.c_size_t),('q1',ctypes.c_size_t),('q2',ctypes.c_size_t),('q3',ctypes.c_size_t),('q4',ctypes.c_size_t),('page',ctypes.c_size_t),('peakpage',ctypes.c_size_t)]
def peak_rss():
    c=_Mem(); c.cb=ctypes.sizeof(c); k=ctypes.windll.kernel32; p=ctypes.windll.psapi; h=k.GetCurrentProcess()
    fn=p.GetProcessMemoryInfo; fn.argtypes=[wintypes.HANDLE,ctypes.POINTER(_Mem),wintypes.DWORD]; fn.restype=wintypes.BOOL
    return int(c.peak) if fn(h,ctypes.byref(c),c.cb) else 0
def seq(kind,seed,n,meta):
    s=seed; out=[]
    for i in range(n):
        if kind=='delayed': s=(s*1103515245+12345)&0x7fffffff; out.append(1.0 if s%7==0 else 0.0)
        elif kind=='parity': s=(1664525*s+1013904223)&0xffffffff; out.append(float((s>>8)&1))
        else: s=(22695477*s+1)&0xffffffff; b=float((s>>11)&1); out.append(b if i<meta else 1-b)
    return out
def targets(kind,x,meta):
    if kind=='delayed': return [x[i-meta] if i>=meta else .5 for i in range(len(x))]
    if kind=='parity': return [float(int(x[i-meta[0]])^int(x[i-meta[1]])) if i>=meta[1] else .5 for i in range(len(x))]
    return [x[i] if i<meta else 1-x[i] for i in range(len(x))]
def mae(pred,y,w=16): return sum(abs(pred[i]-y[i]) for i in range(w,len(y)))/(len(y)-w)
def case(name,kind,tm,vm,seed):
    t0=time.perf_counter(); tracemalloc.start(); tr=seq(kind,seed,320,tm); te=seq(kind,seed+10000,320,vm); yt=targets(kind,tr,tm); yv=targets(kind,te,vm)
    # Controls are explicit and local: constant-history and fixed nonlinear window.
    mean=sum(yt[16:])/(len(yt)-16); bp=[mean]*len(te)
    fixed=[0.0]*len(te)
    for i in range(len(te)):
        h=te[max(0,i-3):i]; vals=h+[0.0]*(3-len(h)); fixed[i]=sum(vals)/3
    m=ReservoirReadout(seed=5900+seed).fit(tr,yt); pred=m.predict_sequence(te); restored=ReservoirReadout.from_json(json.loads(json.dumps(m.to_json()))); rp=restored.predict_sequence(te)
    _,py=tracemalloc.get_traced_memory(); tracemalloc.stop()
    return {'config':name,'seed':seed,'base_mae':mae(bp,yv),'fixed_window_mae':mae(fixed,yv),'reservoir_mae':mae(pred,yv),'reload_exact':pred==rp,'subprocess_replay_pending':True,'elapsed_seconds':time.perf_counter()-t0,'peak_python_bytes':py,'peak_rss_bytes':peak_rss(),'parameters':m.size*m.size+3*m.size+1,'samples':len(tr)-16}
def run():
    rows=[case(*cfg,s) for cfg in CONFIGS for s in SEEDS]
    return {'experiment':'R59-recurrent-reservoir-closure','baseline_prior_result':13,'gate':15,'rows':rows,'case_count':len(rows),'reservoir_wins_fixed':sum(r['reservoir_mae']<r['fixed_window_mae'] for r in rows),'reservoir_matches_or_beats_base':sum(r['reservoir_mae']<=r['base_mae'] for r in rows),'reload_exact':all(r['reload_exact'] for r in rows)}
if __name__=='__main__': print(json.dumps(run()))
