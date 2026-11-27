"""Private cumulative variants; no agent imports."""
from collections import deque
from kairo_r15.environment import INITIAL,ALPHABET,step


def expand(threshold,window):
    initial=(INITIAL,0);ids={initial:'s0'};queue=deque([initial]);transitions={}
    while queue:
        base,count=state=queue.popleft();edges={}
        for action in ALPHABET:
            value=min(threshold+int(window),count+int(action=='look' and base[:2]==(1,1)))
            closed=value==threshold if window else value>=threshold
            target,output=step(base,action,int(closed));pair=(target,value)
            if pair not in ids:ids[pair]=f's{len(ids)}';queue.append(pair)
            edges[action]=[ids[pair],output]
        transitions[ids[state]]=edges
    return {'initial':'s0','alphabet':ALPHABET,'transitions':transitions}
