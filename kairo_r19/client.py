"""Learner sees a reset-query API, public goal and an experience-derived macro."""
import json
import sys
from kairo_r15.planner import advance


def raw(macro, count):
    return macro['prefix'] + [macro['repeat']]*count + macro['suffix']


def interrupted(macro, count, threshold):
    if threshold is None or threshold <= 1: return None
    middle = []
    for i in range(count):
        if i and i % (threshold-1) == 0: middle.append(macro['interruption'])
        middle.append(macro['repeat'])
    return macro['prefix'] + middle + macro['suffix']


def fit(samples):
    failures = [k for k,v in samples.items() if not v]
    threshold = min(failures) if failures else None
    consistent = threshold is None or all(v == (k < threshold) for k,v in samples.items())
    return {'status':'conditional_monotonic' if consistent else 'nonmonotonic_observed',
        'threshold':threshold if consistent else None,
        'scope':'raw reset macro counts 0..32; threshold hypothesis assumes monotonicity'}


def satisfies(goal, outputs):
    progress = 0
    for output in outputs:
        progress, violation = advance(goal,progress,output)
        if violation: return False
    return progress == len(goal['require'])


def run(boot, call):
    macro = boot['macro']['macro']; goal = boot['goal']; bounds = boot['protocol']['macro']
    cache = {}; samples = {}; trace = []; queries = symbols = 0
    def ask(word, purpose):
        nonlocal queries,symbols
        key = tuple(word)
        if key not in cache:
            assert len(word) <= bounds['word_limit']
            assert queries < bounds['query_budget'] and symbols+len(word) <= bounds['symbol_budget']
            response = call({'op':'query','word':word,'purpose':purpose})
            assert len(response['outputs']) == len(word)
            cache[key] = response['outputs']; queries += 1; symbols += len(word)
            trace.append({'word':word,'outputs':response['outputs'],'purpose':purpose})
        return cache[key]
    def probe(count):
        outputs = ask(raw(macro,count),'profile')
        value = outputs[-len(macro['suffix']):] == macro['suffix_outputs']
        samples[count] = value
        return value
    limit = bounds['profile_limit']
    if boot['policy'] == 'sweep_macro':
        for count in range(limit+1): probe(count)
    else:
        assert boot['policy'] == 'adaptive_macro'
        low = 0; high = None
        if not probe(0): high = 0
        else:
            count = 1
            while count <= limit:
                if not probe(count): high = count; break
                low = count; count *= 2
        if high is not None:
            while high-low > 1:
                middle = (high+low)//2
                if probe(middle): low = middle
                else: high = middle
            for count in sorted({max(0,high-1),high,min(limit,high+1),min(limit,2*high),limit}): probe(count)
    hypothesis = fit(samples)
    count = 0
    for output in goal['require']:
        if output != macro['repeat_output']: break
        count += 1
    proposed = raw(macro,count)
    observed = ask(proposed,'raw_goal_validation')
    validation = [{'kind':'raw','word':proposed,'outputs':observed,'accepted':satisfies(goal,observed)}]
    if not validation[-1]['accepted']:
        proposed = interrupted(macro,count,hypothesis['threshold'])
        if proposed is not None and len(proposed) <= boot['protocol']['action_budget']:
            observed = ask(proposed,'interruption_validation')
            validation.append({'kind':'interrupted','word':proposed,'outputs':observed,'accepted':satisfies(goal,observed)})
        else: proposed = None
    actions = []; progress = 0; status = 'macro_conditional_abstention'
    if proposed is not None and validation[-1]['accepted']:
        call({'op':'restart'}); status = 'incomplete'
        for action in proposed:
            response = call({'op':'step','action':action})
            progress, violation = advance(goal,progress,response['output'])
            actions.append({'action':action,'output':response['output'],'progress':progress})
            if violation: status = 'violation'; break
            if progress == len(goal['require']): status = 'success'; break
    return {'policy':boot['policy'],'samples':{str(k):v for k,v in sorted(samples.items())},
        'hypothesis':hypothesis,'validations':validation,'query_trace':trace,'queries':queries,
        'input_symbols':symbols,'actions':actions,'status':status,'final_progress':progress}


def main():
    boot = json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request),flush=True)
        return json.loads(sys.stdin.readline())
    result = run(boot,call)
    print(json.dumps({'op':'result','result':result}),flush=True)


if __name__ == '__main__': main()
