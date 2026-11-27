"""Fresh-seed replication using the frozen event-stream head."""
from __future__ import annotations
import json, hashlib
from pathlib import Path
from .experiment import ROOT, YieldHead, run_episode

SEEDS=tuple(range(5200,5212)); CONDITIONS=('valid','missing','permuted'); POLICIES=('s','r0','n2_integrity')
def main():
    primary=json.loads((ROOT/'verification'/'EVENT_STREAM_AUDIT.json').read_text()); head=YieldHead(); state=primary['network_state']; head.network.w1=state['w1']; head.network.b1=state['b1']; head.network.w2=state['w2']; head.network.b2=state['b2']; results={}
    for condition in CONDITIONS:
        results[condition]={}
        for policy in POLICIES:
            rows=[run_episode(seed,policy,head,condition) for seed in SEEDS]; rewards=[row['reward'] for row in rows]; results[condition][policy]={'episodes':len(rows),'steps':sum(r['steps'] for r in rows),'reward':sum(rewards),'episode_rewards':rewards}
    source=ROOT/'kairo_event_stream'/'experiment.py'; source_hash=hashlib.sha256(source.read_bytes()).hexdigest(); model_hash=hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest(); out=ROOT/'verification'/'EVENT_STREAM_FRESH_REPLICATION.json'; out.write_text(json.dumps({'fresh_seeds':SEEDS,'conditions':CONDITIONS,'policies':POLICIES,'retrained':False,'source_sha256':source_hash,'frozen_model_sha256':model_hash,'results':results},indent=2)+'\n'); print(json.dumps(results,indent=2,sort_keys=True))
if __name__=='__main__': main()
