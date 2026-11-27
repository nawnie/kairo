"""Evaluator-only execution and exhaustive reachable-product comparison."""
from collections import deque


def execute(target,word):
    state=target['initial'];output=[]
    for a in word:
        state,y=target['transitions'][state][a]
        output.append(y)
    return tuple(output)


def equivalence(target,learned):
    if tuple(target['alphabet'])!=tuple(learned['alphabet']): raise ValueError('alphabet mismatch')
    queue=deque([(target['initial'],0,())]);seen={(target['initial'],0)};checked=0
    while queue:
        t,h,word=queue.popleft()
        for i,a in enumerate(target['alphabet']):
            tn,ty=target['transitions'][t][a]
            hn,hy=learned['transitions'][h][i]
            checked+=1
            if ty!=hy:
                return {'equivalent':False,'counterexample':word+(a,),'reachable_pairs':len(seen),'transitions_checked':checked}
            if (tn,hn) not in seen:
                seen.add((tn,hn));queue.append((tn,hn,word+(a,)))
    return {'equivalent':True,'counterexample':None,'reachable_pairs':len(seen),'transitions_checked':checked}
