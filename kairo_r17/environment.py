"""Evaluator-only new worlds. R15 worlds remain unchanged."""
from collections import deque
from kairo_r15.environment import step as prior_step,ALPHABET,INITIAL


def step(state,action,phase):
    if phase<=2:return prior_step(state,action,phase)
    if phase==3 and action=='take_parcel' and state[3]==0:
        if state[:2]==(1,1):return (*state[:3],1),'parcel_collected'
        return state,'no_parcel_here'
    if phase==4 and action=='look' and state[:2]==(2,1):return state,'room:annex'
    if phase not in (3,4):raise ValueError('unknown phase')
    return prior_step(state,action,0)


def expand(phase):
    ids={INITIAL:'s0'};queue=deque([INITIAL]);transitions={}
    while queue:
        state=queue.popleft();edges={}
        for action in ALPHABET:
            target,output=step(state,action,phase)
            if target not in ids:ids[target]=f's{len(ids)}';queue.append(target)
            edges[action]=[ids[target],output]
        transitions[ids[state]]=edges
    return {'initial':'s0','alphabet':ALPHABET,'transitions':transitions}
