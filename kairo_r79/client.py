"""R79 client: reuse the R44 workflow with a staged closure learner."""
from copy import deepcopy

import kairo_r44.client as base
from kairo_r18.feedback import FeedbackLearner


class IncrementalFeedbackLearner(FeedbackLearner):
    """Start from direct signatures; grow suffixes only after collisions."""

    def __init__(self, alphabet, query, protocol, seeds, screening_budget, priority_words):
        staged = deepcopy(protocol)
        learning = dict(staged)
        learning["initial_suffix_depth"] = 1
        learning["initial_suffix_cap"] = len(alphabet)
        learning["selective_suffix_depth"] = 1
        learning["suffix_growth_cap"] = 48
        staged.update(learning)
        super().__init__(alphabet, query, staged, seeds, screening_budget, priority_words)
        self.events.append({"type": "r79_staged_closure", "initial_suffix_depth": 1,
                            "initial_suffix_cap": len(alphabet),
                            "selective_suffix_depth": 1,
                            "suffix_growth_cap": 48})


base.FeedbackLearner = IncrementalFeedbackLearner
run = base.run

if __name__ == "__main__":
    import json
    import sys
    boot = json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request), flush=True)
        return json.loads(sys.stdin.readline())
    print(json.dumps({"op": "result", "result": run(boot, call)}), flush=True)
