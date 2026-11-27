"""Evaluator-only hidden counter and latch expansion."""
from collections import deque
from kairo_r15.environment import step as prior_step,ALPHABET,INITIAL


def step(state,action,threshold):
    base,count,latched=state
    if not latched:
        count=count+1 if action=='look' and base[:2]==(1,1) else 0
        if count>=threshold:latched=True;count=0
    target,output=prior_step(base,action,1 if latched else 0)
    return (target,count,latched),output


def expand(threshold):
    initial=(INITIAL,0,False);ids={initial:'s0'};queue=deque([initial]);transitions={}
    while queue:
        state=queue.popleft();edges={}
        for action in ALPHABET:
            target,output=step(state,action,threshold)
            if target not in ids:ids[target]=f's{len(ids)}';queue.append(target)
            edges[action]=[ids[target],output]
        transitions[ids[state]]=edges
    return {'initial':'s0','alphabet':ALPHABET,'transitions':transitions}
