"""Recognition among acquired models, with optional bounded fresh guards."""
from collections import deque
from itertools import combinations
from kairo_r11.model import Model
from kairo_r15.client import digest
from kairo_r15.planner import plan


def distinguish(left,right):
    if left.alphabet!=right.alphabet:raise ValueError('incompatible model alphabets')
    queue=deque([(0,0,())]);seen={(0,0)}
    while queue:
        a,b,prefix=queue.popleft()
        for i,action in enumerate(left.alphabet):
            na,oa=left.transitions[a][i];nb,ob=right.transitions[b][i]
            word=prefix+(action,)
            if oa!=ob:return word
            if (na,nb) not in seen:seen.add((na,nb));queue.append((na,nb,word))
    return None


def transition_cover(model):
    access={0:()};queue=deque([0])
    while queue:
        state=queue.popleft()
        for action,(target,_) in zip(model.alphabet,model.transitions[state]):
            if target not in access:access[target]=access[state]+(action,);queue.append(target)
    words=set(access.values())
    words.update(word+(a,) for word in access.values() for a in model.alphabet)
    return sorted(words,key=lambda w:(len(w),w))


def recognize(artifacts,goal,action_budget,word,observed,query,protocol,guarded):
    pool={digest(a):a for a in artifacts if a and a['model'] is not None}
    models={key:Model.from_dict(a['model']) for key,a in pool.items()}
    candidates=sorted(key for key,m in models.items() if m.run(word)==tuple(observed))
    record={'pool_hashes':sorted(pool),'trigger_word':list(word),'trigger_observed':list(observed),
        'trigger_survivors':candidates.copy(),'probes':[],'selected_hash':None,'status':None,'guarded':guarded}
    seen={tuple(word)};dq=ds=gq=gs=0
    def finish(status,key=None):
        record.update(status=status,selected_hash=key,discrimination_queries=dq,discrimination_symbols=ds,
                      guard_queries=gq,guard_symbols=gs)
        return pool[key] if key else None,record
    while len(candidates)>1:
        words=[w for a,b in combinations(candidates,2) if (w:=distinguish(models[a],models[b])) is not None]
        if not words:break
        probe=min(words,key=lambda w:(len(w),w))
        if dq>=protocol['discrimination_queries'] or ds+len(probe)>protocol['discrimination_symbols'] or len(probe)>protocol['recognition_word_limit']:
            return finish('discrimination_budget_fallback')
        predictions={key:list(models[key].run(probe)) for key in candidates}
        actual=list(query('discrimination',list(probe)));dq+=1;ds+=len(probe);seen.add(probe)
        remaining=[key for key in candidates if predictions[key]==actual]
        record['probes'].append({'kind':'discrimination','word':list(probe),'predictions':predictions,
            'observed':actual,'survivors':remaining.copy()})
        candidates=remaining
    if not candidates:return finish('no_compatible_archive_fallback')
    selected=candidates[0];model=models[selected];record['equivalent_final_candidates']=candidates.copy()
    if not guarded:return finish('provisional_discrimination_accept',selected)
    proposed=plan(model,goal,action_budget)
    guard_words=([tuple(proposed)] if proposed is not None else [])+transition_cover(model)
    unique=[]
    for probe in guard_words:
        if probe not in seen:unique.append(probe);seen.add(probe)
    record['guard_candidate_words']=[list(w) for w in unique]
    for probe in unique:
        if gq>=protocol['guard_queries'] or gs+len(probe)>protocol['guard_symbols'] or len(probe)>protocol['recognition_word_limit']:
            return finish('provisional_guard_budget_accept',selected)
        predicted=list(model.run(probe));actual=list(query('guard',list(probe)));gq+=1;gs+=len(probe)
        record['probes'].append({'kind':'guard','word':list(probe),'predictions':{selected:predicted},
            'observed':actual,'survivors':[selected] if predicted==actual else []})
        if actual!=predicted:return finish('guard_mismatch_fallback')
    return finish('provisional_guard_cover_accept',selected)
