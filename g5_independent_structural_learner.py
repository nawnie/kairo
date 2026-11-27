"""Independent bounded observation learner for a generated phase/latch grammar."""

from __future__ import annotations

from itertools import product
import json
import sys


cfg = json.loads(open(sys.argv[1], encoding="utf-8").read())
alphabet = tuple(cfg["alphabet"])
query_budget = int(cfg.get("query_budget", 30000))
max_suffix_depth = int(cfg.get("max_suffix_depth", 3))
check_depth = int(cfg.get("check_depth", 6))
cache: dict[tuple[str, ...], tuple[str, ...]] = {}
queries = 0


def words(depth: int):
    yield ()
    for size in range(1, depth + 1):
        yield from product(alphabet, repeat=size)


def ask(word: tuple[str, ...]) -> tuple[str, ...]:
    global queries
    if word in cache:
        return cache[word]
    if queries >= query_budget:
        raise RuntimeError("query budget exhausted")
    print(json.dumps({"word": list(word)}), flush=True)
    line = sys.stdin.readline()
    if not line:
        raise RuntimeError("worker closed query channel")
    output = tuple(json.loads(line)["outputs"])
    if len(output) != len(word) or any(type(item) is not str for item in output):
        raise ValueError("invalid output word")
    cache[word] = output
    queries += 1
    return output


def signature(prefix: tuple[str, ...], suffixes: list[tuple[str, ...]]) -> tuple[tuple[str, ...], ...]:
    return tuple(ask(prefix + suffix)[len(prefix):] for suffix in suffixes)


def build_model(prefixes: set[tuple[str, ...]], suffixes: list[tuple[str, ...]]):
    rows = {prefix: signature(prefix, suffixes) for prefix in sorted(prefixes, key=lambda x: (len(x), x))}
    representatives = {}
    for prefix, row in rows.items():
        representatives.setdefault(row, prefix)
    access = list(representatives.values())
    state_by_row = {row: index for index, row in enumerate(representatives)}
    transitions = []
    for prefix in access:
        state_row = rows[prefix]
        row_transitions = []
        for action in alphabet:
            extended = prefix + (action,)
            extended_row = signature(extended, suffixes)
            if extended_row not in state_by_row:
                return None
            row_transitions.append({
                "next": state_by_row[extended_row],
                "output": ask(extended)[-1],
            })
        transitions.append(row_transitions)
    return {"alphabet": list(alphabet), "transitions": transitions, "access_words": [list(x) for x in access]}


def run_model(model: dict, word: tuple[str, ...]) -> tuple[str, ...]:
    state = 0
    index = {action: i for i, action in enumerate(model["alphabet"])}
    output = []
    for action in word:
        edge = model["transitions"][state][index[action]]
        output.append(edge["output"])
        state = edge["next"]
    return tuple(output)


def learn() -> dict:
    suffixes = list(words(max_suffix_depth))
    prefixes: set[tuple[str, ...]] = {()}
    rounds = []
    model = None
    for round_number in range(8):
        changed = True
        while changed:
            changed = False
            rows = {prefix: signature(prefix, suffixes) for prefix in sorted(prefixes, key=lambda x: (len(x), x))}
            known_rows = set(rows.values())
            frontier = sorted(
                {prefix + (action,) for prefix in prefixes for action in alphabet} - prefixes,
                key=lambda x: (len(x), x),
            )
            for candidate in frontier:
                if signature(candidate, suffixes) not in known_rows:
                    prefixes.add(candidate)
                    changed = True
                    break
            if changed:
                continue
            groups = {}
            for prefix, row in rows.items():
                groups.setdefault(row, []).append(prefix)
            for group in groups.values():
                if len(group) < 2:
                    continue
                anchor = group[0]
                for other in group[1:]:
                    for action in alphabet:
                        left = signature(anchor + (action,), suffixes)
                        right = signature(other + (action,), suffixes)
                        if left != right:
                            for suffix, lvalue, rvalue in zip(suffixes, left, right):
                                if lvalue != rvalue:
                                    candidate = (action,) + suffix
                                    if candidate not in suffixes:
                                        suffixes.append(candidate)
                                        changed = True
                                    break
                            break
                    if changed:
                        break
                if changed:
                    break
        model = build_model(prefixes, suffixes)
        if model is None:
            continue
        counterexample = None
        checked = 0
        for word in words(check_depth):
            if not word:
                continue
            checked += 1
            if ask(word) != run_model(model, word):
                counterexample = word
                prefixes.update(word[:size] for size in range(len(word) + 1))
                break
        rounds.append({"round": round_number, "states": len(model["transitions"]), "checked": checked, "counterexample": list(counterexample) if counterexample else None})
        if counterexample is None:
            return {"status": "provisional_no_counterexample_in_bounded_probes", "model": model, "queries": queries, "rounds": rounds, "suffixes": [list(x) for x in suffixes], "scope": "independent phase/latch structural learner; bounded conformance only"}
    return {"status": "round_budget_exhausted", "model": model, "queries": queries, "rounds": rounds, "suffixes": [list(x) for x in suffixes], "scope": "independent phase/latch structural learner; bounded conformance only"}


try:
    result = learn()
except Exception as exc:
    result = {"status": "learner_error", "error": str(exc), "queries": queries, "model": None}
print(json.dumps({"result": result}), flush=True)
