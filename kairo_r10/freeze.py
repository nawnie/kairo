"""Evaluator-only temporal mechanisms, frozen before repair implementation."""
import hashlib
from pathlib import Path
import random

from kairo_r6a.programs import Experiment
from kairo_r7.freeze import write


def origin():
    return {'actions':0,'since_reset':0,'zero':0,'one':0,'reads':0,'waits':0,'resets':0}


def step(spec,exp,state):
    state=dict(state)
    state['resets']+=exp['resets']
    state['waits']+=exp['waits']
    if exp['resets']: state['since_reset']=0
    rows=[]
    for action in exp['actions']:
        row=[]
        for _ in range(exp['reads']):
            v=state[spec.get('feature','actions')]
            if spec['kind']=='stable': phase=0
            elif spec['kind']=='recurrent': phase=(v//spec['period'])%2
            elif spec['kind']=='reversing': phase=int(spec['start']<=v<spec['stop'])
            else: phase=int(v>=spec['threshold'])
            row.append(spec['base'][action]^phase)
            state['reads']+=1
        rows.append(tuple(row))
        state['actions']+=1
        state['since_reset']+=1
        state['one' if action else 'zero']+=1
    return tuple(rows),state


def generate(root):
    if (root/'FREEZE.json').exists(): raise FileExistsError('Do not replace R10 fixtures')
    specs=[]
    for threshold in (47,79,131,223,389,997):
        specs.append({'kind':'threshold','group':'global','feature':'actions','threshold':threshold,'base':[0,0]})
    for threshold in (7,23,61,149):
        specs.append({'kind':'threshold','group':'reset_relative','feature':'since_reset','threshold':threshold,'base':[0,1]})
    for feature,threshold in (('zero',41),('one',181)):
        specs.append({'kind':'threshold','group':'action_specific','feature':feature,'threshold':threshold,'base':[1,0]})
    for threshold in (63,257):
        specs.append({'kind':'threshold','group':'read_relative','feature':'reads','threshold':threshold,'base':[0,1]})
    specs += [{'kind':'stable','group':'stable','base':[b,b]} for b in (0,1)]
    specs += [{'kind':'recurrent','group':'recurrent','feature':'actions','period':p,'base':[0,1]} for p in (17,53)]
    specs += [{'kind':'reversing','group':'reversing','feature':'actions','start':a,'stop':b,'base':[0,0]}
              for a,b in ((55,139),(113,271))]
    rng=random.Random(10610)
    controls=[Experiment(rng.randrange(3),rng.randrange(2),tuple(rng.randrange(2) for _ in range(rng.randint(1,3))),rng.choice((1,2))).to_dict() for _ in range(8)]
    public=[]
    for i,spec in enumerate(specs,1):
        spec['id']=f'world_{i:02d}'
        state=origin()
        evidence=[]
        for exp in controls:
            obs,state=step(spec,exp,state)
            evidence.append({'experiment':exp,'observation':obs})
        public.append({'dataset_id':spec['id'],'initial_evidence':evidence})
    write(root/'public.json',public)
    write(root/'private_truth.json',{s['id']:s for s in specs})
    write(root/'PROTOCOL.json',{'seed':10610,'worlds':len(specs),'diagnostic_budget':20,'challenge_trials':192,
                              'initial_trials':8,'r9_delayed_regression':True})
    write(root/'FREEZE.json',{'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.glob('*.json'))},
                            'frozen_before_continuation_implementation':True})
    print(root/'FREEZE.json')


if __name__=='__main__': generate(Path(__file__).resolve().parents[1]/'datasets/r10')
