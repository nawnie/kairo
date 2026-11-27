"""Prior experiments enter the table only through observed counterexamples."""
from kairo_r11.learn import order
from kairo_r12.compact import CompactLearner


def candidates(alphabet,seeds,access):
    prior={tuple(w) for w in seeds['access_words']}
    suffixes={tuple(w) for w in seeds['suffixes']}
    words=set(prior)
    words.update(p+s for p in prior for s in suffixes|{(a,) for a in alphabet})
    words.update(p+s for p in access for s in suffixes)
    return order(words)


class ScreenedLearner(CompactLearner):
    def __init__(self,alphabet,query,protocol,seeds,screening_budget=10000):
        cold={'policy':'cold','access_words':[],'suffixes':[]}
        super().__init__(alphabet,query,protocol,cold)
        self.prior_seeds=seeds
        self.screening_budget=screening_budget
        self.screen_queries=self.screen_symbols=self.screen_comparisons=self.screen_accepts=0

    def screen(self,model,access):
        before_queries=self.queries;before_symbols=self.symbols
        comparisons=0;accepted=None;skipped=0
        try:
            for word in candidates(self.alphabet,self.prior_seeds,access):
                if word not in self.cache and self.screen_queries>=self.screening_budget:
                    skipped+=1;continue
                before=self.queries;symbols_before=self.symbols
                try:observed=self.ask(word)
                finally:
                    self.screen_queries+=self.queries-before
                    self.screen_symbols+=self.symbols-symbols_before
                comparisons+=1;self.screen_comparisons+=1
                predicted=model.run(word)
                if observed!=predicted:
                    accepted=word;self.screen_accepts+=1
                    self.events.append({'type':'screening_counterexample','word':word,
                        'predicted':predicted,'observed':observed})
                    return word
            return None
        finally:
            self.events.append({'type':'screening_pass','query_index_before':before_queries,
                'query_index_after':self.queries,'queries':self.queries-before_queries,
                'input_symbols':self.symbols-before_symbols,'comparisons':comparisons,
                'accepted_word':accepted,'uncached_words_skipped_at_quota':skipped,
                'table_prefixes_unchanged_during_screen':len(self.prefixes)})

    def counterexample(self,model,access,depth=None):
        before=self.screen_comparisons
        word=self.screen(model,access)
        if word is not None:return word,self.screen_comparisons-before
        result,count=super().counterexample(model,access,depth)
        return result,count+self.screen_comparisons-before

    def run(self):
        result=super().run()
        result['screening']={'queries':self.screen_queries,'input_symbols':self.screen_symbols,
            'comparisons_including_cached':self.screen_comparisons,'accepted_counterexamples':self.screen_accepts,
            'query_quota':self.screening_budget,'query_quota_is_part_of_total_budget':True,
            'seed_table_entries_added_without_counterexample':0}
        return result
