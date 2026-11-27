import json
import sys
from itertools import product

alphabet = tuple(json.loads(open(sys.argv[1]).read())['alphabet'])
budget = 100000
queries = 0
cache = {}
print(json.dumps({'ready': True}), flush=True)

def ask(word):
    global queries
    word = tuple(word)
    if word not in cache:
        if queries >= budget:
            raise RuntimeError('query_budget_exhausted')
        print(json.dumps({'word': list(word)}), flush=True)
        cache[word] = json.loads(sys.stdin.readline())
        queries += 1
    return cache[word]

def row(word, suffixes):
    ordered = sorted(suffixes, key=lambda x: (len(x), x))
    return tuple(ask(tuple(word) + tuple(s)) for s in ordered)

def stabilize(S, E):
    while True:
        rows = {s: row(s, E) for s in S}
        known = set(rows.values())
        frontier = sorted({s + (a,) for s in S for a in alphabet}, key=lambda x: (len(x), x))
        extra = next((t for t in frontier if row(t, E) not in known), None)
        if extra is not None:
            S.add(extra)
            continue
        groups = {}
        for s, value in rows.items(): groups.setdefault(value, []).append(s)
        added = False
        for members in groups.values():
            for left in members:
                for right in members[1:]:
                    for a in alphabet:
                        lr, rr = row(left + (a,), E), row(right + (a,), E)
                        if lr != rr:
                            ordered = sorted(E, key=lambda x: (len(x), x))
                            witness = next(e for e, x, y in zip(ordered, lr, rr) if x != y)
                            candidate = (a,) + tuple(witness)
                            if candidate not in E:
                                E.add(candidate); added = True; break
                    if added: break
                if added: break
            if added: break
        if not added: return rows

def build(S, E, rows):
    reps = {}
    for s in sorted(S, key=lambda x: (len(x), x)): reps.setdefault(rows[s], s)
    ids = {r: i for i, r in enumerate(reps)}
    transitions, accepting = [], []
    for r, s in reps.items():
        # The row columns are ordered suffixes, not guaranteed to place the
        # empty suffix at index zero.  Read the representative's acceptance
        # directly so suffix refinement cannot relabel a DFA state.
        accepting.append(bool(ask(s)))
        transitions.append([ids[row(s + (a,), E)] for a in alphabet])
    return {'alphabet': list(alphabet), 'transitions': transitions, 'accepting': accepting}

def run_model(model, word):
    state = 0
    for a in word: state = model['transitions'][state][alphabet.index(a)]
    return model['accepting'][state]

S, E = {()}, {()}
model = None
try:
    for _ in range(10):
        rows = stabilize(S, E); model = build(S, E, rows); counterexample = None
        for length in range(11):
            for word in product(alphabet, repeat=length):
                if ask(word) != run_model(model, word): counterexample = word; break
            if counterexample is not None: break
        if counterexample is None: break
        S.update(counterexample[:i] for i in range(len(counterexample) + 1))
    else: raise RuntimeError('round_budget_exhausted')
    result = {'status': 'exact_in_bounded_conformance', 'model': model, 'queries': queries,
              'suffixes': [list(x) for x in sorted(E, key=lambda x: (len(x), x))],
              'access_words': [list(x) for x in sorted(S, key=lambda x: (len(x), x))]}
except RuntimeError as exc:
    result = {'status': str(exc), 'model': model, 'queries': queries}
print(json.dumps({'result': result}), flush=True)
