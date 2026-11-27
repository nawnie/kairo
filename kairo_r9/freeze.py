"""Evaluator-owned specification and fixtures, frozen before learner integration."""
import hashlib
from pathlib import Path
import random

from kairo_r6a.programs import Experiment
from kairo_r6b.reference import execute as ast_execute
from kairo_r7.freeze import step as boolean_step,write


def step(spec,exp,state=(0,0,0,0)):
    kind=spec['kind']
    if kind=='circuit':
        return ast_execute(spec['ast'],exp,state)
    if kind=='boolean':
        return boolean_step(spec,exp,state)
    memory,context,phase,pulse=state
    if kind=='delayed':
        rows=[]
        for _ in exp['actions']:
            rows.append(tuple(int(memory>=50) for _ in range(exp['reads'])))
            memory+=1
        return tuple(rows),(memory,context,phase,pulse)
    if kind=='boolean_sensor':
        rows,new=boolean_step(spec,exp,(memory,context,0,0))
        observed=[]
        for row in rows:
            readings=[]
            for bit in row:
                readings.append(bit ^ spec['sensor'][phase])
                phase=(phase+1)%len(spec['sensor'])
            observed.append(tuple(readings))
        return tuple(observed),(new[0],new[1],phase,0)
    if exp['resets']:
        memory=0
    rows=[]
    for action in exp['actions']:
        address=2*memory+action
        rows.append(tuple(spec['outputs'][address] for _ in range(exp['reads'])))
        memory=spec['transitions'][address]
    return tuple(rows),(memory,0,0,0)


def circuit(outputs,transitions,context=(),sensor=(),reset='reliable'):
    node={'op':'mealy','states':2,'outputs':outputs,'transitions':transitions}
    if context: node={'op':'context_xor','mask_by_action':context,'child':node}
    if sensor: node={'op':'sensor_xor','mask_by_read_phase':sensor,'child':node}
    if reset!='reliable': node={'op':'reset_gate','mode':reset,'child':node}
    return node


def generate(root):
    if (root/'FREEZE.json').exists():
        raise FileExistsError('Do not replace frozen R9 fixtures')
    specs=[]
    for transitions,outputs in (
        ([1,1,2,2,0,0],[0,0,0,0,1,1]),
        ([1,2,2,0,0,1],[0,0,0,1,1,0]),
        ([1,0,2,0,0,0],[0,1,0,1,1,0]),
        ([2,1,0,2,1,0],[1,0,0,1,0,0])):
        specs.append({'kind':'machine','group':'three_state','transitions':transitions,'outputs':outputs})
    for ast in (
        circuit([0,1,1,0],[1,0,0,1],context=[1,0],sensor=[0,1,0]),
        circuit([0,0,1,1],[1,1,0,0],sensor=[0,1],reset='alternate_drop'),
        circuit([1,0,0,1],[1,0,1,0],context=[1,1],reset='double_required'),
        circuit([0,1,1,0],[1,1,0,1],sensor=[1,0,0],reset='double_required')):
        specs.append({'kind':'circuit','group':'composed','ast':ast})
    for update,output in ((120,12),(108,6),(202,9),(83,12)):
        specs.append({'kind':'boolean','group':'context_update','update':update,'output':output})
    specs.extend([
        {'kind':'machine','group':'outside_four_state','transitions':[1,1,2,2,3,3,0,0],'outputs':[0,0,0,0,0,0,1,1]},
        {'kind':'boolean_sensor','group':'outside_cross_family','update':120,'output':12,'sensor':[0,1,0]},
        {'kind':'circuit','group':'outside_four_edits','ast':circuit([0,1,1,0],[1,0,0,1],context=[1,0],sensor=[0,1,0],reset='alternate_drop')},
        {'kind':'delayed','group':'outside_delayed'}])
    rng=random.Random(9509)
    public=[]
    for i,spec in enumerate(specs,1):
        spec['id']=f'world_{i:02d}'
        records=[]
        state=(0,0,0,0)
        for _ in range(8):
            exp=Experiment(rng.randrange(3),rng.randrange(2),tuple(rng.randrange(2) for _ in range(rng.randint(1,3))),rng.choice((1,2))).to_dict()
            obs,state=step(spec,exp,state)
            records.append({'experiment':exp,'observation':obs})
        public.append({'dataset_id':spec['id'],'initial_evidence':records})
    write(root/'public.json',public)
    write(root/'private_truth.json',{s['id']:s for s in specs})
    write(root/'PROTOCOL.json',{'seed':9509,'initial_trials':8,'max_added_trials':20,
                              'worlds':16,'policies':['union','mealy','composed','boolean'],
                              'long_questions':[{'action':a,'waits':w,'trials':20,'actions_per_trial':3} for a,w in ((0,0),(1,0),(0,1),(1,1))]})
    write(root/'FREEZE.json',{'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.glob('*.json'))},
                            'frozen_before_union_implementation':True})
    print(root/'FREEZE.json')


if __name__=='__main__':
    generate(Path(__file__).resolve().parents[1]/'datasets/r9')
