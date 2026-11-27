from .allocate import AllocatingLearner,SOURCES,choose


class DelayedCostLearner(AllocatingLearner):
    def __init__(self,alphabet,query,protocol,seeds,config):
        super().__init__(alphabet,query,protocol,seeds,'adaptive',config)
        self.pending_source=None
        for value in self.stats.values():value.update(rebuild_queries=0,rebuild_symbols=0)

    def stabilize(self):
        source=self.pending_source;left=self.queries;symbols_before=self.symbols
        try:return super().stabilize()
        finally:
            if source is not None:
                self.stats[source]['rebuild_queries']+=self.queries-left
                self.stats[source]['rebuild_symbols']+=self.symbols-symbols_before
                self.events.append({'type':'rebuild_attribution','source':source,
                    'query_index_before':left,'query_index_after':self.queries,
                    'queries':self.queries-left,'input_symbols':self.symbols-symbols_before})
                self.pending_source=None

    def counterexample(self,model,access,depth=None):
        streams=self.streams(model,access,self.protocol['middle_depth'] if depth is None else depth)
        tested=set()
        while streams:
            available=[s for s in SOURCES if s in streams]
            before={s:dict(v) for s,v in self.stats.items()}
            scored={s:{**v,'symbols':v['symbols']+v['rebuild_symbols']} for s,v in self.stats.items()}
            source,reason,self.cursor=choose('adaptive',scored,available,self.batch_number,self.cursor,self.config)
            try:word,exhausted=self.batch(source,streams[source],model,tested,reason,available,before)
            finally:self.events[-1]['score_stats']=scored
            if word is not None:
                self.pending_source=source
                return word,len(tested)
            if exhausted:del streams[source]
        return None,len(tested)

    def run(self):
        result=super().run()
        result['allocation']['policy']='adaptive_delayed'
        result['allocation']['rebuild_cost_is_attribution_not_additional_physical_work']=True
        return result
