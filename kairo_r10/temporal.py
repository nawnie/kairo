"""Exact symbolic intervals in a supplied counter-threshold repair language."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from kairo_r6a.programs import Experiment
from kairo_r9.programs import validate_record

FEATURES=('actions','since_reset','zero','one','reads','waits','resets')
BASES=((0,0),(0,1),(1,0),(1,1))


def frames(exp,counters):
    counts=dict(counters)
    counts['resets']+=exp.resets
    counts['waits']+=exp.waits
    if exp.resets: counts['since_reset']=0
    result=[]
    for action in exp.actions:
        for _ in range(exp.reads):
            result.append((action,dict(counts)))
            counts['reads']+=1
        counts['actions']+=1
        counts['since_reset']+=1
        counts['one' if action else 'zero']+=1
    return result,counts


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':')).encode()


class TemporalSpace:
    def __init__(self):
        self.counters={f:0 for f in FEATURES}
        self.bounds={(f,b):[None,None] for f in FEATURES for b in BASES}
        self.records=[]

    def observe(self,exp,observation):
        obs=tuple(tuple(row) for row in observation)
        validate_record(exp,obs)
        events,after=frames(exp,self.counters)
        for (action,values),y in zip(events,(y for row in obs for y in row)):
            for feature in FEATURES:
                v=values[feature]
                for base in BASES:
                    lo,hi=self.bounds[feature,base]
                    if y^base[action]: hi=v if hi is None else min(hi,v)
                    else: lo=v+1 if lo is None else max(lo,v+1)
                    self.bounds[feature,base]=[lo,hi]
        self.counters=after
        self.records.append({'experiment':exp.to_dict(),'observation':[list(row) for row in obs]})

    def candidates(self):
        return [{'feature':f,'base':list(base),'threshold_min':lo,'threshold_max':hi}
                for (f,base),(lo,hi) in self.bounds.items()
                if lo is not None and hi is not None and lo<=hi]

    def predictions(self,exp):
        events,_=frames(exp,self.counters)
        possible=set()
        for model in self.candidates():
            lo,hi=model['threshold_min'],model['threshold_max']
            # Every threshold between successive event values has the same
            # whole-trial prediction. Preserve correlation across repeated reads.
            thresholds={lo,hi}|{values[model['feature']]+1 for _,values in events
                                if lo<=values[model['feature']]+1<=hi}
            for threshold in thresholds:
                flat=[model['base'][a]^int(v[model['feature']]>=threshold) for a,v in events]
                possible.add(tuple(tuple(flat[i:i+exp.reads]) for i in range(0,len(flat),exp.reads)))
        return possible

    def export(self):
        value={'schema':'kairo.temporal.v1','records':deepcopy(self.records),'counters':dict(self.counters),
               'candidates':self.candidates(),'scope':'provisional supplied threshold language'}
        return {**value,'sha256':hashlib.sha256(canonical(value)).hexdigest()}

    def save(self,path):
        Path(path).write_text(json.dumps(self.export(),indent=2)+'\n')

    @classmethod
    def load(cls,path):
        value=json.loads(Path(path).read_text())
        supplied=value.pop('sha256')
        if supplied!=hashlib.sha256(canonical(value)).hexdigest() or value.get('schema')!='kairo.temporal.v1':
            raise ValueError('temporal state schema or digest mismatch')
        result=cls()
        for record in value['records']:
            raw=record['experiment']
            if any(type(v) is not int for v in (raw['resets'],raw['waits'],raw['reads'],*raw['actions'])):
                raise ValueError('stored controls must be integers')
            result.observe(Experiment.from_dict(raw),record['observation'])
        if result.export()!={**value,'sha256':supplied}:
            raise ValueError('stored learned state disagrees with its observations')
        return result
