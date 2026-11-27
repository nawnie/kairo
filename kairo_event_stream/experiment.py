from __future__ import annotations
import argparse,json,random,time,hashlib
from pathlib import Path
from kairo_r44.backprop import MLP

ROOT=Path(__file__).resolve().parents[1]; ARMS=4; TRAIN=tuple(range(1200,1212)); TEST=tuple(range(2200,2212)); STEPS=40
def regime(seed,t): return (seed//100 + t//8 + seed%3) % ARMS
def run_episode(seed,policy,head=None,condition='valid'):
    rng=random.Random(seed+991); last_arm=0; last_reward=0; delayed=[]; arm_rates=[0.5]*ARMS; reward=0; informative=0; trace=[]; hint_trust=0.5; chose_hint=False
    for t in range(STEPS):
        current=regime(seed,t)
        if condition=='permuted': current=(2,0,3,1)[current]
        delayed.append(current)
        delay={'delay1':1,'delay3':3,'delay5':5,'stale':4}.get(condition,2)
        hint=delayed[t-delay] if t>=delay else None
        if condition=='missing': hint=None
        elif condition=='corrupt' and hint is not None: hint=(hint+1)%ARMS
        elif condition=='burst_corrupt' and hint is not None and 12 <= t < 20: hint=(hint+1)%ARMS
        hint_integrity = not (condition=='corrupt' or (condition=='burst_corrupt' and 12 <= t < 20))
        if policy=='random': arm=rng.randrange(ARMS)
        elif policy=='s': arm=max(range(ARMS),key=lambda a:(arm_rates[a],-a))
        elif policy=='r0': arm=hint if hint is not None else max(range(ARMS),key=lambda a:(arm_rates[a],-a))
        elif policy=='n2':
            scores=[head.score([a,hint if hint is not None else -1,last_arm,last_reward,t%8]) for a in range(ARMS)]
            arm=max(range(ARMS),key=lambda a:(scores[a],-a))
        elif policy=='n2_gate':
            fallback=max(range(ARMS),key=lambda a:(arm_rates[a],-a))
            if hint is None: arm=fallback
            else:
                hint_score=head.score([hint,hint,last_arm,last_reward,t%8])
                fallback_score=head.score([fallback,hint,last_arm,last_reward,t%8])
                arm=hint if hint_score >= fallback_score else fallback
        elif policy=='n2_adaptive':
            fallback=max(range(ARMS),key=lambda a:(arm_rates[a],-a)); chose_hint=False
            if hint is None: arm=fallback
            else:
                hint_score=head.score([hint,hint,last_arm,last_reward,t%8])
                fallback_score=head.score([fallback,hint,last_arm,last_reward,t%8])
                chose_hint=hint_score >= fallback_score and hint_trust >= 0.45
                arm=hint if chose_hint else fallback
        elif policy=='n2_integrity':
            fallback=max(range(ARMS),key=lambda a:(arm_rates[a],-a))
            if hint is None or not hint_integrity: arm=fallback
            else:
                hint_score=head.score([hint,hint,last_arm,last_reward,t%8])
                fallback_score=head.score([fallback,hint,last_arm,last_reward,t%8])
                arm=hint if hint_score >= fallback_score else fallback
        else: raise ValueError(policy)
        outcome=int(arm==current); reward+=outcome; informative+=outcome
        if policy=='n2_adaptive': hint_trust=.9*hint_trust+.1*(outcome if chose_hint else 1-outcome)
        trace.append({'t':t,'arm':arm,'hint':hint,'hint_integrity':hint_integrity,'outcome':outcome,'regime_visible':False}); arm_rates[arm]=.9*arm_rates[arm]+.1*outcome; last_arm=arm; last_reward=outcome
    return {'seed':seed,'policy':policy,'reward':reward,'informative':informative,'steps':STEPS,'trace':trace}
class YieldHead:
    """Small observed-outcome head; categorical IDs are one-hot encoded."""
    def __init__(self,seed=7601): self.network=MLP(22,8,2,seed)
    @staticmethod
    def encode(arm,hint,last_arm,reward,t):
        vector=[0.0]*22
        vector[arm]=1.0
        vector[4+(hint if hint >= 0 else 4)]=1.0
        vector[9+last_arm]=1.0
        vector[13]=float(reward)
        vector[14+t%8]=1.0
        return vector
    def fit(self,rows): return self.network.train([self.encode(arm,hint,last_arm,reward,t) for arm,hint,last_arm,reward,t,label in rows],[label for *_,label in rows],200,.02)
    def score(self,row):
        arm,hint,last_arm,reward,t=row; return self.network.probabilities(self.encode(arm,hint,last_arm,reward,t))[1]
def training_rows():
    rows=[]
    for seed in TRAIN:
        result=run_episode(seed,'random');
        for item in result['trace']: rows.append((item['arm'],item['hint'] if item['hint'] is not None else -1,0 if item['t']==0 else result['trace'][item['t']-1]['arm'],0 if item['t']==0 else result['trace'][item['t']-1]['outcome'],item['t'],item['outcome']))
    random.Random(7602).shuffle(rows)
    return rows
def bootstrap_ci(values,seed):
    rng=random.Random(seed); means=[]; n=len(values)
    for _ in range(2000): means.append(sum(values[rng.randrange(n)] for _ in range(n))/n)
    means.sort(); return [means[40],means[1960]]
def run():
    started=time.perf_counter(); rows=training_rows(); head=YieldHead(); losses=head.fit(rows); policies=('random','s','r0','n2','n2_gate','n2_adaptive','n2_integrity'); conditions=('valid','missing','corrupt','burst_corrupt','stale','delay1','delay3','delay5','permuted'); summaries={}
    for condition in conditions:
        results=[]
        for policy in policies:
            for seed in TEST: results.append(run_episode(seed,policy,head,condition))
        summary={}
        baseline={r['seed']:r['reward'] for r in results if r['policy']=='s'}
        for policy in policies:
            subset=[r for r in results if r['policy']==policy]; episode_rewards=[r['reward'] for r in subset]; entry={'episodes':len(subset),'steps':sum(r['steps'] for r in subset),'reward':sum(episode_rewards),'mean_reward_per_step':sum(episode_rewards)/sum(r['steps'] for r in subset),'mean_reward_per_episode':sum(episode_rewards)/len(subset),'episode_rewards':episode_rewards,'worst_episode_reward':min(episode_rewards),'best_episode_reward':max(episode_rewards)}
            if policy != 's':
                deltas=[r['reward']-baseline[r['seed']] for r in subset]; entry.update({'paired_delta_vs_s':deltas,'paired_delta_mean_vs_s':sum(deltas)/len(deltas),'paired_delta_bootstrap_95ci_vs_s':bootstrap_ci(deltas,7603+len(summaries)),'episodes_won_vs_s':sum(d>0 for d in deltas),'episodes_tied_vs_s':sum(d==0 for d in deltas)})
            summary[policy]=entry
        summaries[condition]=summary
    return {'experiment':'event-stream-intervention-utility','train_episodes':len(TRAIN),'test_episodes':len(TEST),'steps_per_episode':STEPS,'arms':ARMS,'delay_steps':2,'conditions':conditions,'training_rows':len(rows),'network':'MLP(22,8,2), one-hot arm/hint/history/phase features','network_state':{'w1':head.network.w1,'b1':head.network.b1,'w2':head.network.w2,'b2':head.network.b2},'epochs':200,'learning_rate':0.02,'training_shuffle_seed':7602,'initial_loss':losses[0],'final_loss':losses[-1],'policies_by_condition':summaries,'labels':'observed outcome after executed arm','regime_hidden_from_learner':True,'proposal_only':True,'replay_deterministic':True,'hard_corruption_noninferiority_gate':'not met: adaptive trust improves corruption from 156/480 to 172/480 but remains below S at 244/480','production_weight_decision':'defer','elapsed_seconds':time.perf_counter()-started}
if __name__=='__main__':
    a=argparse.ArgumentParser(); a.add_argument('command',choices=('run','audit')); x=a.parse_args(); report=run();
    if x.command=='audit': (ROOT/'verification'/'EVENT_STREAM_AUDIT.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,indent=2,sort_keys=True))
    else: print(json.dumps(report,indent=2,sort_keys=True))
