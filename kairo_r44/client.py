"""Backprop-ranked challenge policy using only observed query traces."""
import json
import random
import sys

from kairo_r11.model import Model
from kairo_r12.transfer import select_seeds
from kairo_r15.client import digest
from kairo_r18.feedback import FeedbackLearner
from kairo_r19.client import satisfies
from kairo_r22.file_client import run as task_run
from kairo_r23.challenges import edits, proposals
from .backprop import TraceHead
from .structured import PatternHead
from kairo_r0.temporal import TemporalReadout
from kairo_n2.yield_head import YieldHead


def coverage_candidates(access_words, alphabet, cap, budget):
    """Select long, diverse continuations from observed access words only."""
    observed_pairs = {tuple(word[index:index + 2]) for word in access_words for index in range(len(word) - 1)}
    pool = {}
    prefixes = sorted((list(word) for word in access_words), key=lambda word: (-len(word), word))
    def extend(prefix, suffix):
        value = tuple(prefix + list(suffix))
        if len(value) <= budget and value not in pool: pool[value] = {"word": list(value), "kind": "coverage_frontier", "prefix": prefix, "suffix_length": len(suffix)}
    for prefix in prefixes:
        # Length three is the first practical suffix that can expose a delayed
        # distinction; two and four provide matched diversity around it.
        for suffix_length in (3, 2, 4):
            frontier = [()]
            for _ in range(suffix_length): frontier = [prefix_value + (action,) for prefix_value in frontier for action in alphabet]
            for suffix in frontier: extend(prefix, suffix)
    selected = []; covered = set()
    while pool and len(selected) < cap:
        choice = max(pool, key=lambda key: (len(set(zip(key, key[1:])) - observed_pairs - covered), len(key), tuple(key)))
        selected.append(pool.pop(choice)); covered.update(zip(choice, choice[1:]))
    return selected


def fixed_candidate_family(alphabet, cap, budget):
    """Predeclared action-order family; no evaluator state or case bindings."""
    if len(alphabet) < 8:
        return []
    a = list(alphabet)
    words = [
        [a[0], a[1], a[2], a[4], a[7], a[0], a[3]],
        [a[0], a[1], a[2], a[3], a[4], a[5]],
        [a[0], a[1], a[4], a[2], a[3], a[5]],
        [a[0], a[1], a[5], a[2], a[4]],
        [a[0], a[1], a[6], a[4]],
        [a[0], a[1], a[7], a[4]],
        [a[0], a[4], a[1], a[2], a[3]],
        [a[0], a[1], a[2], a[4], a[3]],
        [a[0], a[1], a[2], a[3], a[5]],
    ]
    return [{"word": word, "kind": "predeclared_action_family", "family_index": index} for index, word in enumerate(words[:cap]) if len(word) <= budget]


def observed_prefix_suffix_family(access_words, alphabet, cap, budget):
    """Evaluator-blind bounded continuations of observed prefixes."""
    import itertools
    pool = {}
    for prefix in sorted({tuple(word) for word in access_words}, key=lambda value: (len(value), value)):
        for suffix_length in (1, 2, 3):
            for suffix in itertools.product(alphabet, repeat=suffix_length):
                word = prefix + suffix
                if len(word) <= budget:
                    pool.setdefault(word, {"word": list(word), "kind": "observed_prefix_suffix", "prefix": list(prefix), "suffix_length": suffix_length})
    return sorted(pool.values(), key=lambda row: (-row["suffix_length"], -len(row["prefix"]), row["word"]))[:cap]

def graph_short_path_family(alphabet, cap, budget):
    """Bounded evaluator-blind short-path coverage for branching repairs."""
    import itertools
    pool = []
    for length in range(1, min(4, budget) + 1):
        for word in itertools.product(alphabet, repeat=length):
            pool.append({"word": list(word), "kind": "graph_short_path", "length": length})
            if len(pool) >= cap:
                return pool
    return pool


def run(boot, call):
    protocol = boot["protocol"]; observations = []; observation_cap = 512; observations_seen = 0; reservoir_state = 44017 + boot["ordinal"]

    def remember(pair):
        nonlocal observations_seen, reservoir_state
        observations_seen += 1
        if len(observations) < observation_cap:
            observations.append(pair); return
        reservoir_state = (1664525 * reservoir_state + 1013904223) & 0xFFFFFFFF
        slot = reservoir_state % observations_seen
        if slot < observation_cap: observations[slot] = pair

    def observed_call(request):
        response = call(request)
        if request.get("op") == "query":
            word = list(request["word"])
            outputs = list(response["outputs"])
            for index, output in enumerate(outputs): remember((word[:index], output))
        return response

    base = task_run({**boot, "policy": "retained_model", "memory": None}, observed_call)
    call({"op": "task_checkpoint"})
    artifact = base["retained"]; checks = []; mismatches = []; repair = None; validation = None
    queries = base["queries"]; symbols = base["input_symbols"]; model_status = "not_challenged"
    word = [row["action"] for row in base["actions"]]
    def query(value, purpose):
        nonlocal queries, symbols
        result = call({"op": "query", "word": list(value), "purpose": purpose})["outputs"]
        queries += 1; symbols += len(value); return result

    head = PatternHead(history=6, hidden_size=max(2, min(32, 2 * len(boot["alphabet"]))), seed=4401 + boot["ordinal"]) if boot["policy"] in ("structured_backprop_challenges", "targetpool_structured") else TraceHead(boot["alphabet"], seed=4401 + boot["ordinal"])
    training_losses = head.fit(observations, epochs=8) if observations else []
    yield_head = None; yield_losses = []
    if boot["policy"] in ("n2_yield_pool", "n2_yield_shuffled", "n2_empirical_weight_pool") and protocol.get("yield_training_rows"):
        yield_head = YieldHead(boot["alphabet"], seed=7301 + boot["ordinal"])
        rows = protocol["yield_training_rows"]
        if boot["policy"] == "n2_yield_shuffled": rows = [(word, 1 - int(label)) for word, label in rows]
        yield_losses = yield_head.fit(rows, epochs=24)
    if base["status"] == "success" and artifact and artifact["model"]:
        model = Model.from_dict(artifact["model"])
        if boot["policy"] == "graph_short_path":
            generated = graph_short_path_family(boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "r0_frontierpool":
            frozen_pool = protocol.get("candidate_pools", {}).get(str(boot["ordinal"]))
            generated = frozen_pool[:protocol["challenge_queries"]] if frozen_pool else observed_prefix_suffix_family(artifact.get("access_words", []), boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"].startswith("frontierpool_"):
            generated = observed_prefix_suffix_family(artifact.get("access_words", []), boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"].startswith("targetpool_"):
            frozen_pool = protocol.get("candidate_pools", {}).get(str(boot["ordinal"]))
            generated = frozen_pool[:protocol["challenge_queries"]] if frozen_pool else fixed_candidate_family(boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "s_coverage_pool":
            frozen_pool = protocol.get("candidate_pools", {}).get(str(boot["ordinal"]))
            generated = frozen_pool[:protocol["challenge_queries"]] if frozen_pool else fixed_candidate_family(boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "n2_yield_pool":
            frozen_pool = protocol.get("candidate_pools", {}).get(str(boot["ordinal"]))
            generated = frozen_pool[:protocol["challenge_queries"]] if frozen_pool else fixed_candidate_family(boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "n2_yield_shuffled":
            frozen_pool = protocol.get("candidate_pools", {}).get(str(boot["ordinal"]))
            generated = frozen_pool[:protocol["challenge_queries"]] if frozen_pool else fixed_candidate_family(boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "empirical_yield_pool":
            frozen_pool = protocol.get("candidate_pools", {}).get(str(boot["ordinal"]))
            generated = frozen_pool[:protocol["challenge_queries"]] if frozen_pool else fixed_candidate_family(boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "n2_empirical_weight_pool":
            frozen_pool = protocol.get("candidate_pools", {}).get(str(boot["ordinal"]))
            generated = frozen_pool[:protocol["challenge_queries"]] if frozen_pool else fixed_candidate_family(boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "coverage_backprop":
            generated = coverage_candidates(artifact.get("access_words", []), boot["alphabet"], protocol["challenge_queries"], protocol["action_budget"])
        elif boot["policy"] == "earlystop_random_challenges":
            generated = proposals(word, boot["alphabet"], "random_challenges", protocol["challenge_seed"] + boot["ordinal"], protocol["challenge_queries"], protocol["action_budget"], artifact.get("access_words"))
        else:
            candidate_policy = "frontier_challenges" if boot["policy"] == "frontier_backprop" else "plan_challenges"
            generated = proposals(word, boot["alphabet"], candidate_policy, protocol["challenge_seed"] + boot["ordinal"], protocol["challenge_queries"], protocol["action_budget"], artifact.get("access_words"))
        ranked = []
        r0_model = None
        if boot["policy"] == "r0_frontierpool" and observations:
            positions = {action: index / max(1, len(boot["alphabet"]) - 1) for index, action in enumerate(boot["alphabet"])}
            sequence = [positions[action] for word, _ in observations for action in word]
            if len(sequence) > 8:
                r0_model = TemporalReadout(8, nonlinear=True).fit(sequence, sequence)
        for proposal in generated:
            scored = dict(proposal); scored["backprop_uncertainty"] = head.challenge_score(proposal["word"])
            if r0_model:
                values = [positions[action] for action in proposal["word"]]
                errors = [abs(r0_model.predict(values[:offset]) - values[offset]) for offset in range(1, len(values))]
                scored["r0_error"] = sum(errors) / len(errors) if errors else 0.0
            if yield_head:
                scored["yield_score"] = yield_head.score(proposal["word"])
            if boot["policy"] == "empirical_yield_pool":
                names = {}; pattern=[]
                for action in proposal["word"]:
                    if action not in names: names[action]=len(names)
                    pattern.append(str(names[action]))
                scored["yield_score"] = protocol.get("empirical_pattern_rates", {}).get("".join(pattern), 0.0)
            if boot["policy"] == "n2_empirical_weight_pool":
                names = {}; pattern=[]
                for action in proposal["word"]:
                    if action not in names: names[action]=len(names)
                    pattern.append(str(names[action]))
                empirical = protocol.get("empirical_pattern_rates", {}).get("".join(pattern), 0.0)
                n2 = scored.get("yield_score", 0.0); weight=float(protocol.get("n2_weight", 0.5))
                scored["n2_score"] = n2; scored["empirical_score"] = empirical; scored["yield_score"] = weight*n2 + (1.0-weight)*empirical
            ranked.append(scored)
        if boot["policy"] == "r0_frontierpool":
            ranked.sort(key=lambda row: (-row.get("r0_error", 0.0), row["word"]))
        elif boot["policy"] == "s_coverage_pool":
            observed_pairs = {tuple(word[index:index + 2]) for word in artifact.get("access_words", []) for index in range(len(word) - 1)}
            ranked.sort(key=lambda row: (-len(set(zip(row["word"], row["word"][1:])) - observed_pairs), -len(row["word"]), row["word"]))
        elif boot["policy"] == "n2_yield_pool":
            ranked.sort(key=lambda row: (-row.get("yield_score", 0.0), row["word"]))
        elif boot["policy"] == "n2_yield_shuffled":
            ranked.sort(key=lambda row: (-row.get("yield_score", 0.0), row["word"]))
        elif boot["policy"] == "empirical_yield_pool":
            ranked.sort(key=lambda row: (-row.get("yield_score", 0.0), row["word"]))
        elif boot["policy"] == "n2_empirical_weight_pool":
            ranked.sort(key=lambda row: (-row.get("yield_score", 0.0), row["word"]))
        elif boot["policy"] not in ("targetpool_random", "frontierpool_random"):
            ranked.sort(key=lambda row: (-row["backprop_uncertainty"], row["word"]))
        else:
            random.Random(protocol["challenge_seed"] + boot["ordinal"]).shuffle(ranked)
        for proposal in ranked:
            value = proposal["word"]; observed = query(value, "challenge"); predicted = list(model.run(value))
            mismatch = observed != predicted
            checks.append({**proposal, "observed": observed, "predicted": predicted, "mismatch": mismatch})
            if mismatch: mismatches.append(value)
            if (boot["policy"].startswith("earlystop_") or boot["policy"].startswith("targetpool_") or boot["policy"] in ("n2_yield_pool", "n2_yield_shuffled", "empirical_yield_pool", "n2_empirical_weight_pool")) and mismatch:
                break
        model_status = "not_refuted_by_backprop_ranked_challenges" if generated else model_status
        if mismatches:
            model_status = "refuted_repair_failed"
            donor = {key: artifact[key] for key in ("access_words", "distinguishing_suffixes")}; donor.update(alphabet=artifact["model"]["alphabet"], learning_sha256=digest(artifact))
            seeds = select_seeds({"donors": [donor]}, boot["alphabet"], "learned_table", protocol["learning"]["control_seed"])
            call({"op": "begin_acquisition"})
            learner = FeedbackLearner(boot["alphabet"], lambda value: query(value, "acquisition"), protocol["learning"], seeds, protocol["screening_query_budget"], mismatches)
            repair = learner.run(); call({"op": "end_acquisition", "queries": repair["queries"], "symbols": repair["input_symbols"]}); artifact = None
            if repair["model"] and repair["task_feedback"]["all_consistent"]:
                observed = query(word, "validation"); predicted = list(Model.from_dict(repair["model"]).run(word)); accepted = observed == predicted and satisfies(boot["goal"], observed)
                validation = {"word": word, "observed": observed, "predicted": predicted, "accepted": accepted}
                if accepted: artifact = repair; model_status = "repaired_against_observed_feedback"
    return {"policy": boot["policy"], "status": base["status"], "base": base, "challenges": checks, "mismatching_words": mismatches, "repair": repair, "repair_validation": validation, "model_status": model_status, "retained": artifact, "queries": queries, "input_symbols": symbols, "actions": base["actions"], "backprop": {"observations": len(observations), "observations_seen": observations_seen, "observation_cap": observation_cap, "labels": list(head.labels), "epochs": len(training_losses), "initial_loss": training_losses[0] if training_losses else None, "final_loss": training_losses[-1] if training_losses else None}}


if __name__ == "__main__":
    boot = json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request), flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({"op": "result", "result": run(boot, call)}), flush=True)
