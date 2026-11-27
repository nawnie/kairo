"""Evaluator-only synthetic delivery simulator and finite-state expansion."""
from collections import deque

ROOMS={(0,0):'entry',(1,0):'lockers',(2,0):'loading_bay',
       (0,1):'storage',(1,1):'workshop',(2,1):'hall'}
MOVES={'north':(0,-1),'south':(0,1),'east':(1,0),'west':(-1,0)}
ALPHABET=sorted([*MOVES,'look','take_key','take_parcel','deliver'])
INITIAL=(0,0,False,0)


def step(state,action,phase):
    x,y,key,parcel=state;position=(x,y)
    if action in MOVES:
        dx,dy=MOVES[action];destination=(x+dx,y+dy)
        if destination not in ROOMS:return state,'blocked'
        edge=frozenset((position,destination))
        if phase>=1 and edge==frozenset(((2,1),(2,0))):return state,'blocked'
        if not key and edge==frozenset(((1,0),(2,0))):return state,'locked'
        return (*destination,key,parcel),'moved'
    if action=='look':return state,'room:'+ROOMS[position]
    if action=='take_key':
        if key:return state,'already_have_key'
        if position==((1,1) if phase==2 else (1,0)):return (x,y,True,parcel),'key_collected'
        return state,'no_key_here'
    if action=='take_parcel':
        if parcel==1:return state,'already_carrying_parcel'
        if parcel==2:return state,'parcel_already_delivered'
        if position==(0,1):return (x,y,key,1),'parcel_collected'
        return state,'no_parcel_here'
    if action=='deliver':
        if position!=(2,0):return state,'not_at_loading_bay'
        if parcel==1:return (x,y,key,2),'delivered'
        return state,'no_parcel_to_deliver'
    raise ValueError('unknown action')


def expand(phase):
    queue=deque([INITIAL]);ids={INITIAL:'s0'};transitions={}
    while queue:
        state=queue.popleft();edges={}
        for action in ALPHABET:
            target,output=step(state,action,phase)
            if target not in ids:ids[target]=f's{len(ids)}';queue.append(target)
            edges[action]=[ids[target],output]
        transitions[ids[state]]=edges
    return {'initial':'s0','alphabet':ALPHABET,'transitions':transitions}
