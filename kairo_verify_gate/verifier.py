"""Kairo's verifier: settle proposer claims by fresh execution and learned models.

Verdicts
--------
VERIFIED     The claim holds. ``basis`` says how strongly:
             * ``fresh_execution`` - settled by actually running the system now
               (concrete output claims, existential claims with a confirmed witness).
             * ``identity`` - logically trivial (two identical sequences).
             * ``model_conditional`` - a universal claim that holds on a model
               Kairo learned within its declared budget. The learned model passed
               only *bounded* conformance testing, so this is NOT a proof about
               the system; it is labeled so everywhere it appears.
REFUTED      The claim is false, shown by a counterexample that was confirmed by
             fresh execution (twice, so a lucky or flaky single run cannot refute).
ABSTAIN      Kairo cannot decide within budget or with the evidence it has. The
             ``reason`` says why (budget, model witness not confirmed,
             nondeterminism, existential claim with no finite counterexample...).
PARSE_ERROR  The proposer's item was not a well-formed claim. Never coerced.

Custody rule: this module only ever sees the system through
``BudgetedExecutor`` (public alphabet + run). It never receives evaluator truth.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field
import random

from kairo_r11.learn import BudgetExceeded as R11BudgetExceeded
from kairo_r11.learn import Learner as R11Learner
from kairo_r11.model import Model
from kairo_r97.discrimination_tree import BudgetExceeded as DTBudgetExceeded
from kairo_r97.discrimination_tree import DiscriminationTreeLearner

from .claims import (Claim, EquivalenceClaim, NeverFollowsClaim, OutputClaim, ParseError,
                     ReachabilityClaim)
from .system import BudgetedExecutor, BudgetExhausted, Meter, NondeterminismObserved, SystemUnderTest


VERIFIED = "VERIFIED"
REFUTED = "REFUTED"
ABSTAIN = "ABSTAIN"
PARSE_ERROR = "PARSE_ERROR"

MODEL_CONDITIONAL_NOTE = ("model-conditional: holds on the model Kairo learned within budget; that "
                          "model passed bounded conformance testing only, so this is not a proof "
                          "about the real system")


# ---------------------------------------------------------------------------
# Declared budgets and learner settings. These are the "declared query budget"
# every universal verdict is conditioned on; they are copied into each verdict.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class VerifierConfig:
    learner: str = "r11"                 # "r11" observation table or "dt" discrimination tree
    learning_query_budget: int = 3000
    learning_symbol_budget: int = 60000
    confirmation_query_budget: int = 400
    confirmation_symbol_budget: int = 20000
    seed: int = 0
    round_budget: int = 60
    # R11 bounded-conformance settings (its built-in equivalence approximation)
    middle_depth: int = 2
    max_middle_depth: int = 3
    random_probes: int = 300
    random_max_length: int = 14
    # DT equivalence-oracle settings (Kairo-side bounded conformance, no truth)
    dt_exhaustive_depth: int = 5
    dt_random_probes: int = 300
    dt_random_max_length: int = 14

    def __post_init__(self) -> None:
        if self.learner not in ("r11", "dt"):
            raise ValueError("learner must be 'r11' or 'dt'")


@dataclass
class Verdict:
    """One claim's outcome, with the evidence and budget that produced it."""

    index: int | None
    verdict: str
    claim: dict | None
    statement: str | None
    basis: str | None = None
    reason: str = ""
    counterexample: dict | None = None
    evidence: dict = field(default_factory=dict)
    budget: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Learned-model query helpers. These reason only about Kairo's own learned
# model (the kairo.symbolic-mealy.v1 format shared by R11 and R97).
# ---------------------------------------------------------------------------
def _step(model: Model, state: int, symbol: str) -> tuple[int, str]:
    return model.transitions[state][model.alphabet.index(symbol)]


def state_after(model: Model, word: tuple[str, ...]) -> int:
    state = 0
    for symbol in word:
        state, _ = _step(model, state, symbol)
    return state


# This block finds a shortest access word for every reachable state of the learned model.
def access_words(model: Model) -> dict[int, tuple[str, ...]]:
    access = {0: ()}
    queue = deque([0])
    while queue:
        state = queue.popleft()
        for symbol in model.alphabet:
            target, _ = _step(model, state, symbol)
            if target not in access:
                access[target] = access[state] + (symbol,)
                queue.append(target)
    return access


# This block searches the pair graph for the shortest continuation that separates two states.
def distinguishing_suffix(model: Model, first: int, second: int) -> tuple[str, ...] | None:
    if first == second:
        return None
    seen = {(first, second)}
    queue = deque([(first, second, ())])
    while queue:
        left, right, word = queue.popleft()
        for symbol in model.alphabet:
            left_next, left_out = _step(model, left, symbol)
            right_next, right_out = _step(model, right, symbol)
            if left_out != right_out:
                return word + (symbol,)
            pair = (left_next, right_next)
            if left_next != right_next and pair not in seen:
                seen.add(pair)
                queue.append((left_next, right_next, word + (symbol,)))
    return None


# This block finds a shortest input word whose last step emits the requested output.
def word_emitting(model: Model, output: str) -> tuple[str, ...] | None:
    access = access_words(model)
    best = None
    for state, prefix in access.items():
        for symbol in model.alphabet:
            if _step(model, state, symbol)[1] == output:
                word = prefix + (symbol,)
                if best is None or (len(word), word) < (len(best), best):
                    best = word
    return best


# This block finds a shortest word that violates "output X never follows input Y".
def never_follows_violation(model: Model, claim: NeverFollowsClaim) -> tuple[str, ...] | None:
    if claim.input not in model.alphabet:
        return None
    best = None
    for state, prefix in access_words(model).items():
        after_y, out_y = _step(model, state, claim.input)
        candidates = []
        if claim.position == "same_step" and out_y == claim.output:
            candidates.append(prefix + (claim.input,))
        if claim.position == "next_step":
            for symbol in model.alphabet:
                if _step(model, after_y, symbol)[1] == claim.output:
                    candidates.append(prefix + (claim.input, symbol))
        for word in candidates:
            if best is None or (len(word), word) < (len(best), best):
                best = word
    return best


def _violates_never_follows(inputs: tuple[str, ...], outputs: tuple[str, ...],
                            claim: NeverFollowsClaim) -> int | None:
    """Return the step index that violates the claim in an observed trace, if any."""
    for index, symbol in enumerate(inputs):
        if symbol != claim.input:
            continue
        if claim.position == "same_step" and outputs[index] == claim.output:
            return index
        if (claim.position == "next_step" and index + 1 < len(outputs)
                and outputs[index + 1] == claim.output):
            return index + 1
    return None


# ---------------------------------------------------------------------------
# The verifier proper. One instance is bound to one system and one budget; the
# learned model is built at most once and reused for every universal claim.
# ---------------------------------------------------------------------------
class Verifier:
    def __init__(self, system: SystemUnderTest, config: VerifierConfig | None = None) -> None:
        self.config = config or VerifierConfig()
        self.executor = BudgetedExecutor(
            system,
            Meter(self.config.learning_query_budget, self.config.learning_symbol_budget),
            Meter(self.config.confirmation_query_budget, self.config.confirmation_symbol_budget))
        self._learned: dict | None = None

    @property
    def system_name(self) -> str:
        return getattr(self.executor.system, "name", "unnamed-system")

    # -- learning -----------------------------------------------------------
    # This block runs the chosen existing learner once, entirely through the
    # metered membership boundary, and remembers the result for later claims.
    def learned_model(self) -> dict:
        if self._learned is not None:
            return self._learned
        before = self.executor.usage()
        try:
            if self.config.learner == "r11":
                result = self._learn_r11()
            else:
                result = self._learn_dt()
        except (NondeterminismObserved, ValueError) as exc:
            result = {"model": None, "converged": False, "status": "nondeterminism_or_invalid_reply",
                      "detail": str(exc)}
        result["learning_usage_before"] = before["learning"]
        result["learning_usage_after"] = self.executor.usage()["learning"]
        self._learned = result
        return result

    def _learn_r11(self) -> dict:
        def query(word):
            try:
                return self.executor.membership(word)
            except BudgetExhausted as exc:
                raise R11BudgetExceeded(str(exc)) from exc

        c = self.config
        protocol = {"seed": c.seed, "query_budget": c.learning_query_budget,
                    "symbol_budget": c.learning_symbol_budget, "round_budget": c.round_budget,
                    "middle_depth": c.middle_depth, "max_middle_depth": c.max_middle_depth,
                    "random_probes": c.random_probes, "random_max_length": c.random_max_length}
        run = R11Learner(self.executor.alphabet, query, protocol).run()
        model = Model.from_dict(run["model"]) if run["model"] else None
        converged = run["status"] == "provisional_no_counterexample_in_bounded_probes"
        return {"learner": "kairo_r11.observation_table", "status": run["status"],
                "converged": converged and model is not None, "model": model,
                "states": len(model.transitions) if model else None,
                "rounds": len(run["rounds"]),
                "conformance": (f"R11 bounded conformance: access x middles up to depth "
                                f"{c.max_middle_depth} x suffixes, plus {c.random_probes} random words "
                                f"up to length {c.random_max_length}")}

    def _learn_dt(self) -> dict:
        c = self.config
        rng = random.Random(c.seed)

        def membership(word):
            try:
                return self.executor.membership(word)
            except BudgetExhausted as exc:
                raise DTBudgetExceeded(str(exc)) from exc

        # Kairo-side bounded equivalence oracle: exhaustive short words, then random words.
        # It compares the candidate with *observations*, never with any hidden truth.
        def equivalence(model: Model):
            alphabet = model.alphabet
            layer = [()]
            for _ in range(c.dt_exhaustive_depth):
                layer = [w + (a,) for w in layer for a in alphabet]
                for word in layer:
                    if membership(word) != model.run(word):
                        return word
            for _ in range(c.dt_random_probes):
                length = rng.randint(1, c.dt_random_max_length)
                word = tuple(rng.choice(alphabet) for _ in range(length))
                if membership(word) != model.run(word):
                    return word
            return None

        limits = {"membership_query_budget": c.learning_query_budget,
                  "input_symbol_budget": c.learning_symbol_budget,
                  "equivalence_query_budget": c.round_budget, "round_budget": c.round_budget}
        run = DiscriminationTreeLearner(self.executor.alphabet, membership, equivalence, limits).run()
        model = Model.from_dict(run["model"]) if run["model"] else None
        return {"learner": "kairo_r97.discrimination_tree", "status": run["status"],
                "converged": run["status"] == "equivalence_oracle_closed" and model is not None,
                "model": model, "states": len(model.transitions) if model else None,
                "rounds": len(run["rounds"]),
                "conformance": (f"DT bounded oracle: all words up to length {c.dt_exhaustive_depth} "
                                f"plus {c.dt_random_probes} random words up to length "
                                f"{c.dt_random_max_length}")}

    def _model_evidence(self, learned: dict) -> dict:
        return {"learner": learned.get("learner"), "learner_status": learned.get("status"),
                "learned_states": learned.get("states"), "conformance": learned.get("conformance"),
                "learning_queries_total": learned["learning_usage_after"]["queries"],
                "learning_symbols_total": learned["learning_usage_after"]["symbols"],
                "learning_query_budget": self.config.learning_query_budget}

    # -- fresh confirmation ---------------------------------------------------
    # Every refutation and every witness is re-executed twice from reset. Both runs
    # must agree with each other (the executor raises on disagreement).
    def _confirm(self, word: tuple[str, ...]) -> tuple[str, ...]:
        first = self.executor.fresh(word)
        second = self.executor.fresh(word)
        if first != second:  # defensive: executor already raises on disagreement
            raise NondeterminismObserved("fresh re-executions disagree")
        return first

    # -- public entry points ---------------------------------------------------
    def check(self, item: Claim | ParseError, index: int | None = None) -> Verdict:
        if isinstance(item, ParseError):
            return Verdict(item.index if index is None else index, PARSE_ERROR, None, None,
                           reason=item.reason, evidence={"raw_item": item.raw_item})
        before = self.executor.usage()
        try:
            verdict = self._dispatch(item, index)
        except BudgetExhausted as exc:
            verdict = Verdict(index, ABSTAIN, item.to_dict(), item.describe(),
                              reason=f"budget exhausted before the claim could be settled: {exc}")
        except NondeterminismObserved as exc:
            verdict = Verdict(index, ABSTAIN, item.to_dict(), item.describe(),
                              reason=f"system behaved non-deterministically or reset is unreliable: {exc}")
        except ValueError as exc:
            # Malformed system replies (wrong output length, non-string outputs) or a
            # learner-detected inconsistency: Kairo cannot trust the boundary, so it abstains.
            verdict = Verdict(index, ABSTAIN, item.to_dict(), item.describe(),
                              reason=f"system boundary returned unusable data: {exc}")
        after = self.executor.usage()
        verdict.budget = {
            "learning_queries_spent_by_this_claim":
                after["learning"]["queries"] - before["learning"]["queries"],
            "confirmation_queries_spent_by_this_claim":
                after["confirmation"]["queries"] - before["confirmation"]["queries"],
            "cumulative": after,
        }
        return verdict

    def check_all(self, items: list) -> list[Verdict]:
        return [self.check(item, item.index if isinstance(item, ParseError) else i)
                for i, item in enumerate(items)]

    def _dispatch(self, claim: Claim, index: int | None) -> Verdict:
        if isinstance(claim, OutputClaim):
            return self._check_output(claim, index)
        if isinstance(claim, ReachabilityClaim):
            return self._check_reachable(claim, index)
        if isinstance(claim, EquivalenceClaim):
            return self._check_equivalent(claim, index)
        if isinstance(claim, NeverFollowsClaim):
            return self._check_never_follows(claim, index)
        raise TypeError(f"unsupported claim type {type(claim).__name__}")

    # -- concrete claim: exact outputs for one input word ---------------------
    def _check_output(self, claim: OutputClaim, index: int | None) -> Verdict:
        observed = self._confirm(claim.inputs)
        if observed == claim.outputs:
            return Verdict(
                index, VERIFIED, claim.to_dict(), claim.describe(), basis="fresh_execution",
                reason="two fresh executions from reset produced exactly the claimed outputs",
                evidence={"inputs": list(claim.inputs), "observed_outputs": list(observed),
                          "fresh_executions": 2})
        mismatch = next(i for i, (o, c) in enumerate(zip(observed, claim.outputs)) if o != c)
        return Verdict(index, REFUTED, claim.to_dict(), claim.describe(), basis="fresh_execution",
                       reason=f"outputs differ first at step {mismatch}",
                       counterexample={"inputs": list(claim.inputs), "observed_outputs": list(observed),
                                       "claimed_outputs": list(claim.outputs),
                                       "first_mismatch_step": mismatch, "fresh_executions": 2})

    # -- existential claim: some word emits this output ------------------------
    def _check_reachable(self, claim: ReachabilityClaim, index: int | None) -> Verdict:
        notes = {}
        # First try the proposer's own witness, if it gave one.
        if claim.witness is not None:
            observed = self._confirm(claim.witness)
            if claim.output in observed:
                return Verdict(index, VERIFIED, claim.to_dict(), claim.describe(),
                               basis="fresh_execution",
                               reason="the proposer's witness emitted the output in two fresh executions",
                               evidence={"witness": list(claim.witness), "observed_outputs": list(observed),
                                         "witness_source": "proposer", "fresh_executions": 2})
            notes["proposer_witness_failed"] = {"witness": list(claim.witness),
                                                "observed_outputs": list(observed)}
        # Otherwise ask Kairo's learned model where the output occurs, then confirm for real.
        learned = self.learned_model()
        model = learned.get("model")
        evidence = {**notes, **self._model_evidence(learned)} if model else {**notes, "learner_status": learned.get("status")}
        if model is None:
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason="no learned model is available within budget to search for a witness",
                           evidence=evidence)
        word = word_emitting(model, claim.output)
        if word is not None:
            observed = self._confirm(word)
            if observed[-1] == claim.output:
                return Verdict(index, VERIFIED, claim.to_dict(), claim.describe(),
                               basis="fresh_execution",
                               reason="Kairo found a witness in its learned model and confirmed it by two fresh executions",
                               evidence={**evidence, "witness": list(word), "observed_outputs": list(observed),
                                         "witness_source": "kairo_learned_model", "fresh_executions": 2})
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason="learned model predicted a witness but fresh execution did not confirm it (model is wrong)",
                           evidence={**evidence, "model_witness": list(word), "observed_outputs": list(observed)})
        # No finite counterexample exists for an existential claim, so Kairo never REFUTES here.
        return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                       reason=("the learned model has no step emitting this output; an existential claim "
                               "has no finite counterexample, so Kairo abstains rather than refuting"),
                       evidence={**evidence, "model_conditional_assessment": "claim appears false",
                                 "model_conditional_note": MODEL_CONDITIONAL_NOTE})

    # -- universal claim: two states behave identically forever ----------------
    def _check_equivalent(self, claim: EquivalenceClaim, index: int | None) -> Verdict:
        if claim.left == claim.right:
            return Verdict(index, VERIFIED, claim.to_dict(), claim.describe(), basis="identity",
                           reason="the two sequences are identical, so the claim holds trivially")
        learned = self.learned_model()
        model = learned.get("model")
        if model is None:
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason=f"no learned model within budget (learner status: {learned.get('status')})",
                           evidence={"learner_status": learned.get("status")})
        evidence = self._model_evidence(learned)
        left_state, right_state = state_after(model, claim.left), state_after(model, claim.right)
        suffix = distinguishing_suffix(model, left_state, right_state)
        if suffix is not None:
            # Confirm the model's separating continuation on the real system.
            left_out = self._confirm(claim.left + suffix)[len(claim.left):]
            right_out = self._confirm(claim.right + suffix)[len(claim.right):]
            if left_out != right_out:
                return Verdict(index, REFUTED, claim.to_dict(), claim.describe(), basis="fresh_execution",
                               reason="a continuation produces different outputs after the two sequences",
                               counterexample={"continuation": list(suffix),
                                               "left_inputs": list(claim.left + suffix),
                                               "left_continuation_outputs": list(left_out),
                                               "right_inputs": list(claim.right + suffix),
                                               "right_continuation_outputs": list(right_out),
                                               "fresh_executions": 4},
                               evidence=evidence)
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason="the learned model separates the states but fresh execution did not confirm it",
                           evidence={**evidence, "model_continuation": list(suffix)})
        if not learned["converged"]:
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason=f"learning stopped before bounded convergence ({learned['status']})",
                           evidence=evidence)
        return Verdict(index, VERIFIED, claim.to_dict(), claim.describe(), basis="model_conditional",
                       reason=MODEL_CONDITIONAL_NOTE,
                       evidence={**evidence, "left_model_state": left_state, "right_model_state": right_state})

    # -- universal claim: output X never follows input Y -----------------------
    def _check_never_follows(self, claim: NeverFollowsClaim, index: int | None) -> Verdict:
        learned = self.learned_model()
        model = learned.get("model")
        if model is None:
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason=f"no learned model within budget (learner status: {learned.get('status')})",
                           evidence={"learner_status": learned.get("status")})
        evidence = self._model_evidence(learned)
        word = never_follows_violation(model, claim)
        if word is not None:
            observed = self._confirm(word)
            step = _violates_never_follows(word, observed, claim)
            if step is not None:
                return Verdict(index, REFUTED, claim.to_dict(), claim.describe(), basis="fresh_execution",
                               reason=f"fresh execution shows output {claim.output!r} at step {step}",
                               counterexample={"inputs": list(word), "observed_outputs": list(observed),
                                               "violating_step": step, "fresh_executions": 2},
                               evidence=evidence)
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason="the learned model predicts a violation but fresh execution did not confirm it",
                           evidence={**evidence, "model_witness": list(word), "observed_outputs": list(observed)})
        if not learned["converged"]:
            return Verdict(index, ABSTAIN, claim.to_dict(), claim.describe(),
                           reason=f"learning stopped before bounded convergence ({learned['status']})",
                           evidence=evidence)
        return Verdict(index, VERIFIED, claim.to_dict(), claim.describe(), basis="model_conditional",
                       reason=MODEL_CONDITIONAL_NOTE, evidence=evidence)
