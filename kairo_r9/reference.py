"""Independent raw enumeration and numeric/AST replay for the union."""
from functools import lru_cache
from itertools import combinations,product

from kairo_r6b.reference import language as circuit_language
from .freeze import step


def reachable(ts,n):
    seen={0}
    for _ in range(n):
        seen|={ts[2*s+a] for s in tuple(seen) for a in (0,1)}
    return len(seen)==n


def minimal(ts,ys,n):
    # Distinguish every pair by exploring pairs of successor states.
    for left,right in combinations(range(n),2):
        pending=[(left,right)]
        seen=set()
        distinguished=False
        while pending:
            x,y=pending.pop()
            if (x,y) in seen:
                continue
            seen.add((x,y))
            if any(ys[2*x+a]!=ys[2*y+a] for a in (0,1)):
                distinguished=True
                break
            pending.extend((ts[2*x+a],ts[2*y+a]) for a in (0,1))
        if not distinguished:
            return False
    return True


def normalized_three(ts,ys):
    mapping=(0,2,1)
    renamed=(tuple(mapping[ts[2*old+a]] for old in mapping for a in (0,1)),
             tuple(ys[2*old+a] for old in mapping for a in (0,1)))
    return (ts,ys)<=renamed


@lru_cache(maxsize=1)
def language():
    result=[]
    for n in (1,2,3):
        for ts in product(range(n),repeat=2*n):
            if not reachable(ts,n):
                continue
            for ys in product((0,1),repeat=2*n):
                if n==3 and not normalized_three(ts,ys):
                    continue
                if minimal(ts,ys,n):
                    result.append((('mealy',ts,ys),{'kind':'machine','transitions':ts,'outputs':ys}))
    for _,ast in circuit_language(3):
        node=ast
        context=sensor=()
        reset='reliable'
        while node['op']!='mealy':
            if node['op']=='context_xor': context=tuple(node['mask_by_action'])
            if node['op']=='sensor_xor': sensor=tuple(node['mask_by_read_phase'])
            if node['op']=='reset_gate': reset=node['mode']
            node=node['child']
        key=('composed',tuple(node['outputs']),tuple(node['transitions']),context,sensor,reset)
        result.append((key,{'kind':'circuit','ast':ast}))
    for u in range(256):
        for o in range(16):
            result.append((('boolean',u,o),{'kind':'boolean','update':u,'output':o}))
    return tuple(sorted(result,key=lambda r:r[0]))


def audit(records,families=('mealy','composed','boolean')):
    found=[]
    checked=0
    for key,spec in language():
        if key[0] not in families:
            continue
        state=(0,0,0,0)
        for exp,obs in records:
            actual,state=step(spec,exp.to_dict(),state)
            checked+=len(exp.actions)
            if actual!=obs:
                break
        else:
            found.append((key,spec,state))
    return found,{'action_predictions':checked}


def answer(spec,state,sequence):
    trace=[]
    for exp in sequence:
        obs,state=step(spec,exp.to_dict(),state)
        trace.append(obs)
    return tuple(trace)
