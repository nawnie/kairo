"""Separate execution-path audit for the frozen event-stream head.

This verifies deployed weights and policy behavior independently of the
experiment runner. It is not an independent training replication.
"""
from __future__ import annotations
import json, math, random
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]; RECEIPT=ROOT/'verification'/'EVENT_STREAM_AUDIT.json'; ARMS=4; TEST=tuple(range(2200,2212)); STEPS=40
def regime(seed,t): return (seed//100+t//8+seed%3)%ARMS
def encode(arm,hint,last_arm,reward,t):
    v=[0.0]*22; v[arm]=1.0; v[4+(hint if hint>=0 else 4)]=1.0; v[9+last_arm]=1.0; v[13]=float(reward); v[14+t%8]=1.0; return v
def score(state,values):
    hidden=[math.tanh(sum(w*x for w,x in zip(row,values))+b) for row,b in zip(state['w1'],state['b1'])]
    logits=[sum(w*x for w,x in zip(row,hidden))+b for row,b in zip(state['w2'],state['b2'])]
    top=max(logits); ex=[math.exp(x-top) for x in logits]; p=ex[1]/sum(ex); return p
def run(seed,policy,state,condition):
    rng=random.Random(seed+991); rates=[.5]*ARMS; last_arm=0; last_reward=0; delayed=[]; total=0
    for t in range(STEPS):
        current=regime(seed,t)
        if condition=='permuted': current=(2,0,3,1)[current]
        delayed.append(current); delay={'delay1':1,'delay3':3,'delay5':5,'stale':4}.get(condition,2); hint=delayed[t-delay] if t>=delay else None
        if condition=='missing': hint=None
        elif condition=='corrupt' and hint is not None: hint=(hint+1)%ARMS
        elif condition=='burst_corrupt' and hint is not None and 12<=t<20: hint=(hint+1)%ARMS
        integrity=not(condition=='corrupt' or (condition=='burst_corrupt' and 12<=t<20))
        fallback=max(range(ARMS),key=lambda a:(rates[a],-a))
        if policy=='s': arm=fallback
        elif policy=='r0': arm=hint if hint is not None else fallback
        elif policy=='n2_integrity' and (hint is None or not integrity): arm=fallback
        elif policy=='n2_integrity': arm=hint if score(state,encode(hint,hint,last_arm,last_reward,t))>=score(state,encode(fallback,hint,last_arm,last_reward,t)) else fallback
        else: arm=rng.randrange(ARMS)
        y=int(arm==current); total+=y; rates[arm]=.9*rates[arm]+.1*y; last_arm=arm; last_reward=y
    return total
def main():
    receipt=json.loads(RECEIPT.read_text()); state=receipt['network_state']; checked={}
    for condition in receipt['conditions']:
        checked[condition]={p:sum(run(seed,p,state,condition) for seed in TEST) for p in ('s','r0','n2_integrity')}
    expected={c:{p:receipt['policies_by_condition'][c][p]['reward'] for p in ('s','r0','n2_integrity')} for c in receipt['conditions']}
    assert checked==expected
    out=ROOT/'verification'/'EVENT_STREAM_INDEPENDENT_EXECUTION.json'; out.write_text(json.dumps({'independent_execution_path':True,'independent_training_replication':False,'checked':checked,'matches_primary_receipt':True},indent=2)+'\n'); print(json.dumps({'matches_primary_receipt':True,'conditions':len(checked),'policies':3},sort_keys=True))
if __name__=='__main__': main()
