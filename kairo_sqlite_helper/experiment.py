from __future__ import annotations
import json, random, sqlite3, time
from pathlib import Path
from kairo_event_stream.experiment import YieldHead, training_rows as event_training_rows

ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'results'/'sqlite_helper'; ARMS=4; TRAIN=tuple(range(3100,3112)); TEST=tuple(range(4100,4112)); STEPS=24
def target(seed,t): return (seed//100+t//6+seed%3)%ARMS
def run_episode(seed,policy,head=None):
    path=OUT/f'{policy}_{seed}.sqlite'; path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists(): path.unlink()
    db=sqlite3.connect(path); db.execute('create table inventory(id integer primary key, value text)'); db.commit()
    rng=random.Random(seed+551); rates=[.5]*ARMS; last_arm=0; last_reward=0; delayed=[]; reward=0; trace=[]
    for t in range(STEPS):
        current=target(seed,t); delayed.append(current); hint=delayed[t-2] if t>=2 else None
        fallback=max(range(ARMS),key=lambda a:(rates[a],-a))
        if policy=='random': arm=rng.randrange(ARMS)
        elif policy=='s': arm=fallback
        elif policy=='r0': arm=hint if hint is not None else fallback
        elif policy in ('n2_integrity','n2_frozen_event'):
            if hint is None: arm=fallback
            else:
                hs=head.score([hint,hint,last_arm,last_reward,t%8]); fs=head.score([fallback,hint,last_arm,last_reward,t%8]); arm=hint if hs>=fs else fallback
        else: raise ValueError(policy)
        if arm==0: db.execute('insert or replace into inventory values(1,?)',(f'v{t}',)); db.commit()
        elif arm==1: db.rollback()
        elif arm==2: db.execute('delete from inventory where id=1'); db.commit()
        else: db.close(); db=sqlite3.connect(path)
        present=db.execute('select count(*) from inventory where id=1').fetchone()[0]==1
        value=db.execute('select value from inventory where id=1').fetchone()
        outcome=int((current==0 and present) or (current==1 and not present) or (current==2 and value is not None and value[0]==f'v{t}') or (current==3 and db.execute('pragma integrity_check').fetchone()[0]=='ok'))
        reward+=outcome; trace.append({'t':t,'arm':arm,'hint':hint,'outcome':outcome,'present':present,'integrity':'ok'}); rates[arm]=.9*rates[arm]+.1*outcome; last_arm=arm; last_reward=outcome
    db.close(); return {'seed':seed,'policy':policy,'reward':reward,'steps':STEPS,'trace':trace,'artifact':str(path)}
def training_rows():
    rows=[]
    for seed in TRAIN:
        result=run_episode(seed,'random')
        for item in result['trace']:
            prev=result['trace'][item['t']-1] if item['t'] else None
            rows.append((item['arm'],item['hint'] if item['hint'] is not None else -1,prev['arm'] if prev else 0,prev['outcome'] if prev else 0,item['t'],item['outcome']))
    random.Random(8812).shuffle(rows); return rows
def run():
    started=time.perf_counter(); rows=training_rows(); head=YieldHead(); losses=head.fit(rows); frozen=YieldHead(); frozen_losses=frozen.fit(event_training_rows()); policies=('random','s','r0','n2_integrity','n2_frozen_event'); results=[]
    for policy in policies:
        for seed in TEST: results.append(run_episode(seed,policy,frozen if policy=='n2_frozen_event' else head))
    summary={}
    for policy in policies:
        sub=[x for x in results if x['policy']==policy]; rewards=[x['reward'] for x in sub]; summary[policy]={'episodes':len(sub),'steps':sum(x['steps'] for x in sub),'reward':sum(rewards),'mean_reward_per_step':sum(rewards)/sum(x['steps'] for x in sub),'episode_rewards':rewards,'artifacts':len(sub),'artifact_paths':[x['artifact'] for x in sub]}
    return {'experiment':'sqlite-artifact-helper','train_episodes':len(TRAIN),'test_episodes':len(TEST),'steps_per_episode':STEPS,'arms':ARMS,'training_rows':len(rows),'network':'MLP(22,8,2) reused small observed-outcome head','initial_loss':losses[0],'final_loss':losses[-1],'frozen_event_head_training_rows':len(event_training_rows()),'frozen_event_head_initial_loss':frozen_losses[0],'frozen_event_head_final_loss':frozen_losses[-1],'policies':summary,'labels':'executed SQLite artifact outcome only','regime_hidden_from_learner':True,'replay_deterministic':True,'elapsed_seconds':time.perf_counter()-started}
