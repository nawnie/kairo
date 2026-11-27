"""The execution boundary between Kairo's verifier and a system under test.

Kairo never receives a system's internal truth (transition table, source, or
evaluator witness). It only receives a ``SystemUnderTest``: a public input
alphabet plus a ``run(word)`` call that resets the system, feeds the word, and
returns the observed outputs. Everything the verifier knows comes through here.

``BudgetedExecutor`` wraps that boundary and meters every execution against two
declared budgets so verdicts can report exactly what they cost:

* the learning budget, spent by the active learner (cached observations allowed);
* the confirmation budget, spent on *fresh* re-executions that confirm a
  counterexample or a witness. Fresh runs always call the system again; they are
  never answered from cache, so a confirmation is real evidence, not memory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Protocol


class SystemUnderTest(Protocol):
    """Anything Kairo can reset and drive: a public alphabet and a run call."""

    name: str
    alphabet: tuple[str, ...]

    def run(self, word: tuple[str, ...]) -> tuple[str, ...]:
        """Reset, feed ``word`` one symbol at a time, return one output per input."""
        ...


@dataclass
class CallableSystem:
    """Adapter: wrap a plain ``run`` function as a SystemUnderTest."""

    name: str
    alphabet: tuple[str, ...]
    run_function: Callable[[tuple[str, ...]], Iterable[str]]

    def run(self, word: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(self.run_function(tuple(word)))


class BudgetExhausted(Exception):
    """Raised when a declared execution budget would be exceeded."""


class NondeterminismObserved(Exception):
    """Raised when two executions of the same prefix disagree (bad reset or nondeterminism)."""


# ---------------------------------------------------------------------------
# Meter: one counter pair (executions, input symbols) per budget pool.
# ---------------------------------------------------------------------------
@dataclass
class Meter:
    query_budget: int
    symbol_budget: int
    queries: int = 0
    symbols: int = 0

    def charge(self, word_length: int, pool: str) -> None:
        if self.queries >= self.query_budget:
            raise BudgetExhausted(f"{pool} query budget ({self.query_budget}) exhausted")
        if self.symbols + word_length > self.symbol_budget:
            raise BudgetExhausted(f"{pool} input-symbol budget ({self.symbol_budget}) exhausted")
        self.queries += 1
        self.symbols += word_length

    def snapshot(self) -> dict:
        return {"queries": self.queries, "symbols": self.symbols,
                "query_budget": self.query_budget, "symbol_budget": self.symbol_budget}


@dataclass
class BudgetedExecutor:
    """Metered, validated access to one system under test.

    The prefix cache records every observation; any later observation that
    contradicts an earlier one raises NondeterminismObserved instead of being
    silently overwritten, because a resettable deterministic system is the
    precondition for every verdict this package gives.
    """

    system: SystemUnderTest
    learning: Meter
    confirmation: Meter
    cache: dict = field(default_factory=lambda: {(): ()})
    fresh_log: list = field(default_factory=list)

    @property
    def alphabet(self) -> tuple[str, ...]:
        return tuple(self.system.alphabet)

    # This block executes one word on the real system and validates the reply shape.
    def _execute(self, word: tuple[str, ...]) -> tuple[str, ...]:
        if any(symbol not in self.alphabet for symbol in word):
            raise ValueError("word contains a symbol outside the system alphabet")
        observed = tuple(self.system.run(tuple(word)))
        if len(observed) != len(word) or any(type(o) is not str for o in observed):
            raise ValueError("system returned an output word of the wrong shape")
        self._record(word, observed)
        return observed

    # This block keeps the prefix cache consistent and flags nondeterminism.
    def _record(self, word: tuple[str, ...], observed: tuple[str, ...]) -> None:
        for size in range(len(word) + 1):
            prefix, value = word[:size], observed[:size]
            previous = self.cache.get(prefix)
            if previous is not None and previous != value:
                raise NondeterminismObserved(
                    f"prefix {list(prefix)} gave {list(previous)} earlier and {list(value)} now")
            self.cache[prefix] = value

    # Learner-facing membership query: cached answers are free, new ones cost learning budget.
    def membership(self, word: Iterable[str]) -> tuple[str, ...]:
        word = tuple(word)
        if word in self.cache:
            return self.cache[word]
        self.learning.charge(len(word), "learning")
        return self._execute(word)

    # Verifier-facing fresh execution: always re-runs the system, costs confirmation budget.
    def fresh(self, word: Iterable[str]) -> tuple[str, ...]:
        word = tuple(word)
        self.confirmation.charge(len(word), "confirmation")
        observed = self._execute(word)
        self.fresh_log.append({"inputs": list(word), "outputs": list(observed)})
        return observed

    def usage(self) -> dict:
        return {"learning": self.learning.snapshot(), "confirmation": self.confirmation.snapshot()}
