"""Budgeted active Mealy learning with a classical discrimination tree.

This is an experimental discrimination-tree learner, not the TTT algorithm.
The learner receives membership answers and counterexamples through callbacks;
target transitions and equivalence truth stay outside this module.
"""

from dataclasses import dataclass, field
from typing import Callable, Iterable

from kairo_r11.model import Model


class BudgetExceeded(Exception):
    """Raised internally when a configured query budget is exhausted."""


@dataclass
class _Node:
    access: tuple[str, ...] | None = None
    suffix: tuple[str, ...] | None = None
    branches: dict[tuple[str, ...], "_Node"] = field(default_factory=dict)

    @property
    def is_leaf(self) -> bool:
        return self.suffix is None


_DEFAULT_LIMITS = {
    "membership_query_budget": 10_000,
    "input_symbol_budget": 100_000,
    "equivalence_query_budget": 100,
    "round_budget": 100,
}


def _ordered(words: Iterable[tuple[str, ...]]) -> list[tuple[str, ...]]:
    return sorted(set(words), key=lambda word: (len(word), word))


class DiscriminationTreeLearner:
    """Learn a resettable deterministic Mealy machine from supplied oracles.

    ``membership`` accepts an input word and returns one output symbol per
    input symbol. ``equivalence`` accepts a candidate :class:`Model` and
    returns either ``None`` when its contract considers the candidate closed,
    or an input word whose observed outputs differ from the candidate.

    A ``None`` result proves only closure under that supplied equivalence
    oracle. An incomplete oracle can support only provisional conclusions.
    """

    def __init__(
        self,
        alphabet: Iterable[str],
        membership: Callable[[tuple[str, ...]], Iterable[str]],
        equivalence: Callable[[Model], Iterable[str] | None],
        limits: dict[str, int] | None = None,
    ) -> None:
        self.alphabet = tuple(sorted(alphabet))
        if (
            not self.alphabet
            or any(type(symbol) is not str or not symbol for symbol in self.alphabet)
            or len(set(self.alphabet)) != len(self.alphabet)
        ):
            raise ValueError("alphabet must contain unique non-empty strings")
        if not callable(membership) or not callable(equivalence):
            raise ValueError("membership and equivalence callbacks are required")

        self.membership_oracle = membership
        self.equivalence_oracle = equivalence
        self.limits = dict(_DEFAULT_LIMITS)
        if limits:
            unknown = set(limits) - set(self.limits)
            if unknown:
                raise ValueError(f"unknown budget names: {sorted(unknown)}")
            self.limits.update(limits)
        if any(type(value) is not int or value < 0 for value in self.limits.values()):
            raise ValueError("budgets must be non-negative integers")

        self.root = _Node(access=())
        self.access_words: set[tuple[str, ...]] = {()}
        self.query_cache: dict[tuple[str, ...], tuple[str, ...]] = {(): ()}
        self.membership_queries = 0
        self.input_symbols = 0
        self.cache_hits = 0
        self.equivalence_queries = 0
        self.events: list[dict[str, object]] = []
        self.rounds: list[dict[str, object]] = []
        self._tree_generation = 0

    def _check_word(self, word: Iterable[str]) -> tuple[str, ...]:
        value = tuple(word)
        if any(type(symbol) is not str or symbol not in self.alphabet for symbol in value):
            raise ValueError("word contains a symbol outside the input alphabet")
        return value

    def _ask(self, word: Iterable[str]) -> tuple[str, ...]:
        word = self._check_word(word)
        if word in self.query_cache:
            self.cache_hits += 1
            return self.query_cache[word]
        if self.membership_queries >= self.limits["membership_query_budget"]:
            raise BudgetExceeded("membership query budget exhausted")
        if self.input_symbols + len(word) > self.limits["input_symbol_budget"]:
            raise BudgetExceeded("input symbol budget exhausted")

        observed = tuple(self.membership_oracle(word))
        if len(observed) != len(word) or any(type(output) is not str for output in observed):
            raise ValueError("membership oracle returned an invalid output word")
        self.membership_queries += 1
        self.input_symbols += len(word)
        for size in range(len(word) + 1):
            prefix = word[:size]
            prefix_output = observed[:size]
            previous = self.query_cache.get(prefix)
            if previous is not None and previous != prefix_output:
                raise ValueError("membership oracle is non-deterministic or reset is unreliable")
            self.query_cache[prefix] = prefix_output
        return observed

    def _state_output(
        self, access: tuple[str, ...], suffix: tuple[str, ...]
    ) -> tuple[str, ...]:
        return self._ask(access + suffix)[len(access) :]

    def _leaves(self, node: _Node | None = None) -> list[_Node]:
        node = self.root if node is None else node
        if node.is_leaf:
            return [node]
        leaves: list[_Node] = []
        for output in sorted(node.branches):
            leaves.extend(self._leaves(node.branches[output]))
        return leaves

    def _route(self, word: tuple[str, ...]) -> _Node | None:
        node = self.root
        while not node.is_leaf:
            assert node.suffix is not None
            output = self._state_output(word, node.suffix)
            node = node.branches.get(output)  # type: ignore[assignment]
            if node is None:
                return None
        return node

    def _sift(self, word: Iterable[str], remember: bool = False) -> _Node:
        word = self._check_word(word)
        if remember:
            self.access_words.add(word)
        node = self.root
        while not node.is_leaf:
            assert node.suffix is not None
            output = self._state_output(word, node.suffix)
            child = node.branches.get(output)
            if child is None:
                child = _Node(access=word)
                node.branches[output] = child
                self.access_words.add(word)
                self._tree_generation += 1
                self.events.append(
                    {"type": "new_observed_branch", "access": word, "output": output}
                )
            node = child
        if node.access is None:
            node.access = word
            self.access_words.add(word)
        return node

    def _replace_leaf(self, old: _Node, new: _Node) -> None:
        if self.root is old:
            self.root = new
            return

        def replace(parent: _Node) -> bool:
            for output, child in tuple(parent.branches.items()):
                if child is old:
                    parent.branches[output] = new
                    return True
                if not child.is_leaf and replace(child):
                    return True
            return False

        if not replace(self.root):
            raise RuntimeError("discrimination-tree leaf became detached")

    def _split_leaf(self, leaf: _Node, suffix: tuple[str, ...], reason: str) -> None:
        if not leaf.is_leaf or not suffix:
            raise ValueError("a leaf and a non-empty discriminator are required")
        members = [word for word in _ordered(self.access_words) if self._route(word) is leaf]
        if leaf.access is not None and leaf.access not in members:
            members.append(leaf.access)
        groups: dict[tuple[str, ...], list[tuple[str, ...]]] = {}
        for word in _ordered(members):
            groups.setdefault(self._state_output(word, suffix), []).append(word)
        if len(groups) < 2:
            raise ValueError("refinement suffix does not distinguish the selected access words")

        internal = _Node(suffix=suffix)
        for output in sorted(groups):
            internal.branches[output] = _Node(access=_ordered(groups[output])[0])
        self._replace_leaf(leaf, internal)
        self._tree_generation += 1
        self.events.append(
            {
                "type": "leaf_split",
                "suffix": suffix,
                "branch_count": len(groups),
                "reason": reason,
            }
        )

    def _separator(
        self, left: tuple[str, ...], right: tuple[str, ...]
    ) -> tuple[str, ...]:
        node = self.root
        while not node.is_leaf:
            assert node.suffix is not None
            left_output = self._state_output(left, node.suffix)
            right_output = self._state_output(right, node.suffix)
            if left_output != right_output:
                return node.suffix
            child = node.branches.get(left_output)
            if child is None:
                raise RuntimeError("known access sequence is missing from the tree")
            node = child
        raise RuntimeError("different leaves have no separating discriminator")

    def _stabilize(self) -> tuple[Model, list[_Node]]:
        while True:
            start_generation = self._tree_generation
            start_accesses = len(self.access_words)

            for word in _ordered(self.access_words):
                self._sift(word)
            for leaf in self._leaves():
                if leaf.access is None:
                    raise RuntimeError("discrimination-tree leaf has no access word")
                for symbol in self.alphabet:
                    self._sift(leaf.access + (symbol,))

            if (
                self._tree_generation != start_generation
                or len(self.access_words) != start_accesses
            ):
                continue

            refined = False
            for leaf in self._leaves():
                assert leaf.access is not None
                representative = leaf.access
                members = [
                    word
                    for word in _ordered(self.access_words)
                    if self._route(word) is leaf
                ]
                generation_before_checks = self._tree_generation
                access_count_before_checks = len(self.access_words)
                for word in members:
                    if word == representative:
                        continue
                    for symbol in self.alphabet:
                        representative_edge = representative + (symbol,)
                        word_edge = word + (symbol,)
                        rep_output = self._ask(representative_edge)[-1]
                        word_output = self._ask(word_edge)[-1]
                        if rep_output != word_output:
                            self._split_leaf(leaf, (symbol,), "edge_output_mismatch")
                            refined = True
                            break

                        rep_target = self._sift(representative_edge)
                        word_target = self._sift(word_edge)
                        if self._tree_generation != generation_before_checks:
                            refined = True
                            break
                        if rep_target is not word_target:
                            distinguishing_suffix = self._separator(
                                representative_edge, word_edge
                            )
                            self._split_leaf(
                                leaf,
                                (symbol,) + distinguishing_suffix,
                                "successor_class_mismatch",
                            )
                            refined = True
                            break
                    if refined:
                        break
                if refined:
                    break

                if (
                    self._tree_generation != generation_before_checks
                    or len(self.access_words) != access_count_before_checks
                ):
                    refined = True
                    break

            if refined:
                continue

            leaves = self._leaves()
            state_id = {id(leaf): index for index, leaf in enumerate(leaves)}
            transitions = []
            for leaf in leaves:
                assert leaf.access is not None
                row = []
                for symbol in self.alphabet:
                    edge = leaf.access + (symbol,)
                    output = self._ask(edge)[-1]
                    target = self._route(edge)
                    if target is None:
                        raise RuntimeError("closed tree has an unrepresented transition")
                    row.append((state_id[id(target)], output))
                transitions.append(tuple(row))
            return Model(self.alphabet, tuple(transitions)), leaves

    def run(self) -> dict[str, object]:
        model: Model | None = None
        status = "round_budget_exhausted"
        try:
            for round_number in range(self.limits["round_budget"]):
                model, leaves = self._stabilize()
                if self.equivalence_queries >= self.limits["equivalence_query_budget"]:
                    status = "equivalence_query_budget_exhausted"
                    break

                counterexample = self.equivalence_oracle(model)
                self.equivalence_queries += 1
                if counterexample is None:
                    status = "equivalence_oracle_closed"
                    self.rounds.append(
                        {
                            "round": round_number,
                            "states": len(model.transitions),
                            "counterexample": None,
                        }
                    )
                    break

                counterexample = self._check_word(counterexample)
                observed = self._ask(counterexample)
                predicted = model.run(counterexample)
                if observed == predicted:
                    raise ValueError("equivalence oracle returned a non-counterexample")
                mismatch_index = next(
                    index
                    for index, (actual, expected) in enumerate(zip(observed, predicted))
                    if actual != expected
                )
                self.rounds.append(
                    {
                        "round": round_number,
                        "states": len(model.transitions),
                        "counterexample": counterexample,
                        "first_output_mismatch": mismatch_index,
                    }
                )
                self.events.append(
                    {
                        "type": "observed_counterexample",
                        "word": counterexample,
                        "first_output_mismatch": mismatch_index,
                    }
                )
                for size in range(len(counterexample) + 1):
                    self.access_words.add(counterexample[:size])
            else:
                status = "round_budget_exhausted"
        except BudgetExceeded as exc:
            status = "membership_budget_exhausted"
            self.events.append({"type": "budget_stop", "detail": str(exc)})

        return {
            "status": status,
            "model": model.to_dict() if model is not None else None,
            "metrics": {
                "membership_queries": self.membership_queries,
                "input_symbols": self.input_symbols,
                "cache_hits": self.cache_hits,
                "observed_prefixes": len(self.query_cache),
                "equivalence_queries": self.equivalence_queries,
            },
            "rounds": self.rounds,
            "events": self.events,
            "access_words": _ordered(self.access_words),
            "discriminators": self._discriminators(),
            "scope": (
                "deterministic resettable Mealy learning; conclusions are bounded "
                "by the supplied membership and equivalence oracles"
            ),
        }

    def _discriminators(self) -> list[tuple[str, ...]]:
        found: list[tuple[str, ...]] = []

        def visit(node: _Node) -> None:
            if node.is_leaf:
                return
            assert node.suffix is not None
            found.append(node.suffix)
            for output in sorted(node.branches):
                visit(node.branches[output])

        visit(self.root)
        return found
