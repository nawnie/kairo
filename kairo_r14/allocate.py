"""Allocate finite probe sources using observed prediction-error yield and cost."""
from fractions import Fraction
from itertools import product
import random
from kairo_r11.learn import BudgetExceeded
from kairo_r12.compact import CompactLearner,compact_suffixes
from kairo_r13.screen import candidates

SOURCES=('donor','systematic','random')


def choose(policy,stats,available,batch_number,cursor,config):
    options=[s for s in SOURCES if s in available]
    if not options:raise ValueError('no available source')
    if policy=='fixed':
        source=next(SOURCES[(cursor+i)%3] for i in range(3) if SOURCES[(cursor+i)%3] in options)
        return source,'cyclic',(SOURCES.index(source)+1)%3
    if policy!='adaptive':raise ValueError('unknown allocation policy')
    untried=[s for s in options if stats[s]['batches']==0]
    if untried:return untried[0],'initial',cursor
    if (batch_number+1)%config['exploration_period']==0:
        return min(options,key=lambda s:stats[s]['batches']),'explore_least_batches',cursor
    source=max(options,key=lambda s:Fraction(stats[s]['hits']+1,stats[s]['symbols']+config['symbol_prior']))
    return source,'observed_yield_per_symbol',cursor


class AllocatingLearner(CompactLearner):
    def __init__(self,alphabet,query,protocol,seeds,policy,config):
        super().__init__(alphabet,query,protocol,{'policy':'cold','access_words':[],'suffixes':[]})
        self.prior_seeds=seeds;self.policy=policy;self.config=config
        if policy not in ('fixed','adaptive'):raise ValueError('unknown allocation policy')
        if any(type(config[k]) is not int or config[k]<=0 for k in
               ('batch_queries','batch_candidates','exploration_period','symbol_prior')):raise ValueError('invalid allocation limit')
        if config['donor_query_budget']<0:raise ValueError('invalid donor quota')
        self.stats={s:{'queries':0,'symbols':0,'hits':0,'batches':0,'comparisons':0} for s in SOURCES}
        self.batch_number=self.cursor=self.hypothesis_number=0

    def streams(self,model,access,depth):
        donor=candidates(self.alphabet,self.prior_seeds,access)
        suffixes=compact_suffixes(model,self.suffixes)
        def systematic():
            for prefix in access:
                for size in range(depth+1):
                    for middle in product(self.alphabet,repeat=size):
                        for suffix in suffixes:yield prefix+middle+suffix
        rng=random.Random(self.protocol['seed']+self.hypothesis_number)
        random_words=[tuple(rng.choice(self.alphabet) for _ in range(rng.randint(1,self.protocol['random_max_length'])))
                      for _ in range(self.protocol['random_probes'])]
        self.events.append({'type':'allocation_hypothesis','number':self.hypothesis_number,
            'states':len(model.transitions),'compact_suffixes':suffixes,
            'donor_candidates':len(donor),'random_candidates':len(random_words)})
        self.hypothesis_number+=1
        result={'systematic':iter(systematic())}
        if donor:result['donor']=iter(donor)
        if random_words:result['random']=iter(random_words)
        return result

    def batch(self,source,stream,model,tested,reason,available,stats_before):
        queries_before=self.queries;symbols_before=self.symbols;examined=compared=duplicates=quota_skips=0
        word_found=None;exhausted=False;interrupted=False
        try:
            while self.queries-queries_before<self.config['batch_queries'] and examined<self.config['batch_candidates']:
                try:word=next(stream)
                except StopIteration:exhausted=True;break
                examined+=1
                if word in tested:duplicates+=1;continue
                if source=='donor' and word not in self.cache and self.stats[source]['queries']>=self.config['donor_query_budget']:
                    quota_skips+=1;continue
                q=self.queries;sy=self.symbols
                try:observed=self.ask(word)
                finally:
                    self.stats[source]['queries']+=self.queries-q
                    self.stats[source]['symbols']+=self.symbols-sy
                tested.add(word);compared+=1;self.stats[source]['comparisons']+=1
                predicted=model.run(word)
                if observed!=predicted:
                    word_found=word;self.stats[source]['hits']+=1
                    self.events.append({'type':'allocation_counterexample','source':source,'word':word,
                        'predicted':predicted,'observed':observed})
                    break
        except BudgetExceeded:
            interrupted=True;raise
        finally:
            self.stats[source]['batches']+=1
            self.events.append({'type':'allocation_batch','batch':self.batch_number,'source':source,
                'reason':reason,'available':available,'stats_before':stats_before,
                'query_index_before':queries_before,'query_index_after':self.queries,
                'queries':self.queries-queries_before,'input_symbols':self.symbols-symbols_before,
                'examined':examined,'comparisons':compared,'duplicates':duplicates,
                'donor_quota_skips':quota_skips,'counterexample':word_found,
                'source_exhausted':exhausted,'budget_interrupted':interrupted})
            self.batch_number+=1
        return word_found,exhausted

    def counterexample(self,model,access,depth=None):
        streams=self.streams(model,access,self.protocol['middle_depth'] if depth is None else depth)
        tested=set()
        while streams:
            available=[s for s in SOURCES if s in streams]
            before={s:dict(v) for s,v in self.stats.items()}
            source,reason,self.cursor=choose(self.policy,self.stats,available,self.batch_number,self.cursor,self.config)
            word,exhausted=self.batch(source,streams[source],model,tested,reason,available,before)
            if word is not None:return word,len(tested)
            if exhausted:del streams[source]
        return None,len(tested)

    def run(self):
        result=super().run()
        result['allocation']={'policy':self.policy,'config':self.config,'source_stats':self.stats,
            'table_queries':self.queries-sum(v['queries'] for v in self.stats.values()),
            'table_symbols':self.symbols-sum(v['symbols'] for v in self.stats.values()),
            'attribution':'first source presenting an observed mismatch; overlapping sources are not independent',
            'estimates_persist_across_hypotheses':True,'estimates_shared_between_targets':False}
        return result
