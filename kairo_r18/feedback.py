"""Prioritize observed-failure words, with fresh labels in each acquisition."""
from kairo_r11.learn import order
from kairo_r11.model import Model
from kairo_r13.screen import ScreenedLearner


class FeedbackLearner(ScreenedLearner):
    def __init__(self,alphabet,query,protocol,seeds,screening_budget,priority_words):
        super().__init__(alphabet,query,protocol,seeds,screening_budget)
        self.priority_words=order({tuple(w) for w in priority_words})
        if any(a not in self.alphabet for w in self.priority_words for a in w):raise ValueError('incompatible feedback word')

    def counterexample(self,model,access,depth=None):
        checks=0
        for word in self.priority_words:
            observed=self.ask(word);predicted=model.run(word);checks+=1
            self.events.append({'type':'task_feedback_check','word':word,'observed':observed,'predicted':predicted,
                'query_index':self.queries,'mismatch':observed!=predicted})
            if observed!=predicted:return word,checks
        result,count=super().counterexample(model,access,depth)
        return result,checks+count

    def run(self):
        result=super().run();model=Model.from_dict(result['model']) if result['model'] else None
        checks=[]
        for word in self.priority_words:
            observed=self.cache.get(word);predicted=model.run(word) if model else None
            checks.append({'word':list(word),'freshly_observed':observed is not None,
                'observed':list(observed) if observed is not None else None,
                'predicted':list(predicted) if predicted is not None else None,
                'consistent':observed is not None and predicted==observed})
        result['task_feedback']={'priority_words':[list(w) for w in self.priority_words],
            'checks':checks,'all_consistent':all(c['consistent'] for c in checks),
            'old_response_labels_loaded':0}
        if not result['task_feedback']['all_consistent']:
            result['rejected_model']=result['model'];result['model']=None
            result['acquisition_stop_before_feedback_rejection']=result['status'];result['status']='feedback_rejected'
        return result
