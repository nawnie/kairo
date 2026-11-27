"""Generic observed reset traces with explicit epoch and hypothesis provenance."""
import copy
from kairo_r15.planner import advance


class Ledger:
    def __init__(self,macro,artifact=None):
        self.macro=macro;self.epoch=0;self.records=[];self.conflicts=[];self.hypotheses=[];self.prefixes={}
        if artifact is not None:
            assert artifact['schema']=='kairo.scoped-evidence.v1'
            for key in ('epoch','records','conflicts','hypotheses'):setattr(self,key,copy.deepcopy(artifact[key]))
            self._rebuild()
            assert self.profile()==artifact['profile']

    def _rebuild(self):
        self.prefixes={}
        for row in self.records:
            if row['epoch']!=self.epoch:continue
            for size in range(len(row['word'])+1):
                key=tuple(row['word'][:size]);value=row['outputs'][:size]
                if key in self.prefixes:assert self.prefixes[key][0]==value
                self.prefixes[key]=(value,row['id'])

    def raw_count(self,word):
        m=self.macro;p,s=m['prefix'],m['suffix']
        if len(word)<len(p)+len(s) or word[:len(p)]!=p or word[-len(s):]!=s:return None
        middle=word[len(p):len(word)-len(s)]
        return len(middle) if all(a==m['repeat'] for a in middle) else None

    def facts(self):
        facts={}
        for row in self.records:
            if row['epoch']!=self.epoch:continue
            count=self.raw_count(row['word'])
            if count is not None:
                value=row['outputs'][-len(self.macro['suffix']):]==self.macro['suffix_outputs']
                if count in facts:assert facts[count]['value']==value
                facts[count]={'value':value,'record_id':row['id']}
        return facts

    def profile(self):
        facts=self.facts();runs=[]
        for n,row in sorted(facts.items()):
            if runs and runs[-1]['end']+1==n and runs[-1]['value']==row['value']:runs[-1]['end']=n
            else:runs.append({'start':n,'end':n,'value':row['value']})
        return {'scope':'observed exact raw reset words in this evidence epoch only','epoch':self.epoch,
            'observed':{str(k):v for k,v in sorted(facts.items())},'contiguous_observed_runs':runs,
            'unobserved_prediction':'unknown','global_model':False}

    def predict(self,count):
        return self.facts().get(count,{}).get('value')

    def _reconcile(self):
        facts=self.facts()
        for hypothesis in self.hypotheses:
            if hypothesis['epoch']!=self.epoch or hypothesis['status']!='conditional_unrefuted':continue
            threshold=hypothesis['claim']['threshold']
            for n,row in sorted(facts.items()):
                if n>32:continue
                predicted=threshold is None or n<threshold
                if predicted!=row['value']:
                    hypothesis['status']='refuted'
                    hypothesis['witness']={'count':n,'predicted':predicted,'observed':row['value'],'record_id':row['record_id']}
                    break

    def register(self,claim,source):
        hypothesis={'id':len(self.hypotheses),'epoch':self.epoch,'source':source,'claim':copy.deepcopy(claim),
            'status':'conditional_unrefuted' if claim['status']=='conditional_monotonic' else 'not_monotonic',
            'witness':None}
        self.hypotheses.append(hypothesis);self._reconcile();return hypothesis['id']

    def observe(self,word,outputs,kind,task):
        word=list(word);outputs=list(outputs);assert len(word)==len(outputs)
        assert all(isinstance(x,str) for x in word+outputs)
        for size in range(1,len(word)+1):
            key=tuple(word[:size]);prior=self.prefixes.get(key)
            if prior is not None and prior[0]!=outputs[:size]:
                old=self.epoch;self.epoch+=1
                self.conflicts.append({'previous_epoch':old,'new_epoch':self.epoch,'task':task,
                    'prefix':list(key),'previous_outputs':prior[0],'observed_outputs':outputs[:size],
                    'prior_record_id':prior[1],'record_id':len(self.records)})
                for h in self.hypotheses:
                    if h['status']=='conditional_unrefuted':h['status']='stale'
                self.prefixes={};break
        row={'id':len(self.records),'epoch':self.epoch,'task':task,'kind':kind,'word':word,'outputs':outputs}
        self.records.append(row)
        for size in range(len(word)+1):self.prefixes[tuple(word[:size])]=(outputs[:size],row['id'])
        self._reconcile();return row['id']

    def candidates(self,goal,budget):
        words={}
        for row in reversed(self.records):
            progress=0
            for i,output in enumerate(row['outputs']):
                progress,violation=advance(goal,progress,output)
                if violation:break
                if progress==len(goal['require']):
                    word=row['word'][:i+1]
                    if len(word)<=budget:words.setdefault(tuple(word),{'word':word,'outputs':row['outputs'][:i+1],
                        'record_id':row['id'],'source_epoch':row['epoch'],'source_task':row['task']})
                    break
        return [words[key] for key in sorted(words,key=lambda w:(len(w),w))]

    def to_dict(self):
        return {'schema':'kairo.scoped-evidence.v1','epoch':self.epoch,'records':copy.deepcopy(self.records),
            'conflicts':copy.deepcopy(self.conflicts),'hypotheses':copy.deepcopy(self.hypotheses),'profile':self.profile()}
