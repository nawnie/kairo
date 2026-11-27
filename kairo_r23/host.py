"""Two bounded acquisitions, matched challenge probes and retained actual files."""
class Host:
    def __init__(self,probe,actual,protocol):
        self.probe=probe;self.actual=actual;self.protocol=protocol;self.events=[]
        self.queries=self.symbols=self.aq=self.asym=self.dq=self.cq=self.csym=self.steps=self.resets=0
        self.stage_queries=self.stage_symbols=0;self.acquisitions=0;self.acquiring=False;self.checkpoint=None

    def handle(self,request):
        op=request['op'];p=self.protocol
        if op=='begin_acquisition':
            assert not self.acquiring and self.acquisitions<p['acquisitions']
            self.acquiring=True;self.acquisitions+=1;self.stage_queries=self.stage_symbols=0;response={}
        elif op=='end_acquisition':
            assert self.acquiring and request['queries']==self.stage_queries and request['symbols']==self.stage_symbols
            self.acquiring=False;response={}
        elif op=='query':
            word=request['word'];assert all(a in self.probe.bindings for a in word)
            assert self.queries+1<=p['total_queries'] and self.symbols+len(word)<=p['total_symbols']
            if self.acquiring:
                assert request['purpose']=='acquisition'
                assert self.stage_queries+1<=p['learning']['query_budget'] and self.stage_symbols+len(word)<=p['learning']['symbol_budget']
                self.stage_queries+=1;self.stage_symbols+=len(word);self.aq+=1;self.asym+=len(word)
            elif request['purpose']=='challenge':
                assert self.checkpoint is not None and self.cq<p['challenge_queries'] and len(word)<=p['action_budget']
                self.cq+=1;self.csym+=len(word)
            else:
                assert request['purpose']=='validation' and self.dq<p['decision_queries'] and len(word)<=p['action_budget']
                self.dq+=1
            self.queries+=1;self.symbols+=len(word);self.probe.reset()
            response={'outputs':[self.probe.step(a) for a in word]}
        elif op=='restart':
            assert not self.acquiring and self.resets==0 and self.checkpoint is None
            self.actual.reset();self.resets+=1;response={}
        elif op=='step':
            assert self.resets==1 and self.steps<p['action_budget'] and self.checkpoint is None
            self.steps+=1;response={'output':self.actual.step(request['action'])}
        elif op=='task_checkpoint':
            assert not self.acquiring and self.checkpoint is None
            self.checkpoint=self.actual.snapshot();response={}
        else:raise ValueError(op)
        self.events.append({'request':request,'response':response});return response
