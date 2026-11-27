"""Continue empirical challenges after agreement; preserve and refute epochs."""
from copy import deepcopy
from kairo_r6a.programs import Experiment
from kairo_r9.programs import validate_record
from kairo_r9.researcher import UnionResearcher
from .temporal import TemporalSpace


def challenge(index):
    if type(index) is not int or index<0: raise ValueError('invalid challenge index')
    block,length,offset=0,1,index
    while offset>=length:
        offset-=length
        length*=2
        block+=1
    words=((0,0,0),(1,1,1),(0,1,0),(1,0,1))
    return Experiment((1+block%2) if offset==0 else 0,int(index%3==0),words[block%4],1+index%2)


class ContinuingResearcher:
    def __init__(self,pool,records,library):
        self.union=UnionResearcher(pool,records,library)
        self.temporal=TemporalSpace()
        for exp,obs in records: self.temporal.observe(exp,obs)
        self.epoch=0
        self.predictions=[]
        self.revocations=[]
        self.pending=None

    def predict(self,exp,phase):
        if self.pending is not None: raise ValueError('observe the pending experiment first')
        if self.union.candidates:
            result=self.union.answers(((exp,),))[0]
            status='conditional_supported' if result['status']=='supported' else 'unresolved'
            value=result['value'][0] if result['value'] is not None else None
            count=len(self.union.candidates)
        else:
            possible=self.temporal.predictions(exp)
            status='provisional_agreement' if len(possible)==1 else 'unresolved'
            value=next(iter(possible)) if len(possible)==1 else None
            count=len(self.temporal.candidates())
        receipt={'id':len(self.predictions),'epoch':self.epoch,'phase':phase,'experiment':exp.to_dict(),
                 'status':status,'value':value,'candidate_count':count}
        self.predictions.append(receipt)
        self.pending=receipt
        return deepcopy(receipt)

    def observe(self,exp,observation):
        obs=tuple(tuple(row) for row in observation)
        validate_record(exp,obs)
        if self.pending is None or self.pending['experiment']!=exp.to_dict():
            raise ValueError('observation has no matching issued prediction')
        receipt=self.pending
        mismatch=receipt['value'] is not None and receipt['value']!=obs
        if mismatch:
            self.revocations.append({'epoch':self.epoch,'refuting_prediction_id':receipt['id'],
                                     'reason':'prediction_contradicted_by_observation',
                                     'prior_status':receipt['status'],
                                     'prediction_ids':[p['id'] for p in self.predictions if p['epoch']==self.epoch and p['value'] is not None],
                                     'historical_observations_preserved':True})
            self.epoch+=1
        self.union.observe(exp,obs)
        self.temporal.observe(exp,obs)
        receipt['observation']=obs
        receipt['matched']=None if receipt['value'] is None else not mismatch
        receipt['remaining_union']=len(self.union.candidates)
        receipt['remaining_repairs']=len(self.temporal.candidates())
        self.pending=None

    def epoch_status(self,epoch):
        return 'assumption_refuted' if any(r['epoch']==epoch for r in self.revocations) else 'not_refuted_by_observed_data'
