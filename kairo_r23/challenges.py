"""Domain-neutral edits derived only from a successful observed action word."""
import random


def edits(word,cap=16,max_length=12):
    word=list(word);rows=[];seen={tuple(word)}
    for index in range(len(word)-1):
        value=list(word);value[index:index+2]=reversed(value[index:index+2])
        if tuple(value) not in seen and len(value)<=max_length:
            rows.append({'word':value,'kind':'adjacent_swap','index':index});seen.add(tuple(value))
    for index in range(len(word)):
        value=word[:index]+word[index+1:]
        if tuple(value) not in seen and len(value)<=max_length:
            rows.append({'word':value,'kind':'deletion','index':index});seen.add(tuple(value))
    return rows[:cap]


def proposals(word,alphabet,policy,seed,cap=16,max_length=12,observed_prefixes=None):
    if policy=='frontier_challenges':
        # Extend prefixes Kairo actually observed while acquiring the model.
        # No operation meanings or evaluator state are used here.
        prefixes=observed_prefixes or [word]
        rows=[];seen=set()
        for prefix in prefixes:
            for first in alphabet:
                for action in alphabet:
                    value=tuple(list(prefix)+[first,action])
                    if value not in seen and len(value)<=max_length:
                        rows.append({'word':list(value),'kind':'observed_frontier','prefix':list(prefix),
                                     'action_pair':[first,action]})
                        seen.add(value)
        return rows[:cap]
    rows=edits(word,cap,max_length)
    if policy=='plan_challenges':return rows
    if policy=='retain':return []
    if policy!='random_challenges':raise ValueError(policy)
    rng=random.Random(seed)
    return [{'word':[rng.choice(alphabet) for _ in row['word']],'kind':'matched_length_random','index':i}
        for i,row in enumerate(rows)]
