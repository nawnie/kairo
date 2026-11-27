"""Typed claims an advisory proposer may make about a resettable black-box system.

A "system" here is a deterministic, resettable finite-state tool: every query
starts from reset, feeds a sequence of input symbols, and observes one output
symbol per input. Proposers (an LLM, a script, or nothing) may only *claim*
things about that system. Claims are data; they never become truth until the
verifier in ``verifier.py`` checks them by fresh execution or learning.

Parsing is deliberately strict. A proposer's raw text must be one JSON object
of the form ``{"claims": [ ... ]}`` (optionally wrapped in exactly one
```json fenced block, because chat models habitually add one). Anything else,
including extra keys, wrong types, unknown kinds, or symbols outside the
system's declared input alphabet, becomes a visible PARSE_ERROR item. Nothing is
silently dropped, repaired, or coerced.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Union


# ---------------------------------------------------------------------------
# Parsing limits: these bound how much execution a single proposal can demand,
# so a hostile or rambling proposer cannot make Kairo spend unbounded budget.
# ---------------------------------------------------------------------------
MAX_CLAIMS_PER_PROPOSAL = 32
MAX_WORD_LENGTH = 64
MAX_SYMBOL_LENGTH = 32

# The four claim kinds Kairo currently knows how to check.
KIND_OUTPUT = "output_for_inputs"
KIND_EQUIVALENT = "equivalent_sequences"
KIND_REACHABLE = "output_reachable"
KIND_NEVER_FOLLOWS = "never_follows"
CLAIM_KINDS = (KIND_OUTPUT, KIND_EQUIVALENT, KIND_REACHABLE, KIND_NEVER_FOLLOWS)

# "never_follows" needs an explicit position so the claim has exactly one meaning:
#   same_step: on any step whose input is Y, the output emitted on that step is not X
#   next_step: on the step immediately after any Y step, the output emitted is not X
NEVER_FOLLOWS_POSITIONS = ("same_step", "next_step")


# ---------------------------------------------------------------------------
# Claim records. Each claim is frozen and knows whether it is a universal
# statement (needs learning to support) or a concrete/existential one (can be
# settled by executing one finite witness).
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class OutputClaim:
    """'Feeding these inputs after reset yields exactly these outputs.'"""

    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    kind: str = KIND_OUTPUT
    universal: bool = False

    def describe(self) -> str:
        return f"after reset, inputs {list(self.inputs)} produce outputs {list(self.outputs)}"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "inputs": list(self.inputs), "outputs": list(self.outputs)}


@dataclass(frozen=True)
class EquivalenceClaim:
    """'The states reached by these two input sequences behave identically forever.'

    This is Nerode equivalence: for every continuation word w, the outputs on w
    after ``left`` equal the outputs on w after ``right``. It is universal.
    """

    left: tuple[str, ...]
    right: tuple[str, ...]
    kind: str = KIND_EQUIVALENT
    universal: bool = True

    def describe(self) -> str:
        return (f"the state after {list(self.left)} and the state after {list(self.right)} "
                "respond identically to every future input sequence")

    def to_dict(self) -> dict:
        return {"kind": self.kind, "left": list(self.left), "right": list(self.right)}


@dataclass(frozen=True)
class ReachabilityClaim:
    """'Some input sequence makes the system emit this output.' (existential)

    An optional witness lets the proposer say which sequence it believes works.
    """

    output: str
    witness: tuple[str, ...] | None = None
    kind: str = KIND_REACHABLE
    universal: bool = False

    def describe(self) -> str:
        return f"output {self.output!r} is reachable from reset"

    def to_dict(self) -> dict:
        value = {"kind": self.kind, "output": self.output}
        if self.witness is not None:
            value["witness"] = list(self.witness)
        return value


@dataclass(frozen=True)
class NeverFollowsClaim:
    """'Output X never follows input Y' with an explicit position (universal)."""

    input: str
    output: str
    position: str
    kind: str = KIND_NEVER_FOLLOWS
    universal: bool = True

    def describe(self) -> str:
        where = ("on the same step as" if self.position == "same_step"
                 else "on the step right after")
        return f"output {self.output!r} is never emitted {where} input {self.input!r}"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "input": self.input, "output": self.output,
                "position": self.position}


Claim = Union[OutputClaim, EquivalenceClaim, ReachabilityClaim, NeverFollowsClaim]


@dataclass(frozen=True)
class ParseError:
    """A proposal item (or the whole proposal) that could not be read as a claim.

    ``index`` is the claim's position in the list, or None when the whole
    proposal text was unreadable. ``raw_item`` keeps what the proposer sent.
    """

    index: int | None
    reason: str
    raw_item: object = None


# ---------------------------------------------------------------------------
# Low-level field validators. Each one raises ValueError with a short reason;
# the item parser converts that into a ParseError for that one item.
# ---------------------------------------------------------------------------
def _symbol(value: object, field: str, alphabet: tuple[str, ...] | None) -> str:
    if type(value) is not str or not value or len(value) > MAX_SYMBOL_LENGTH:
        raise ValueError(f"{field} must be a non-empty string of at most {MAX_SYMBOL_LENGTH} chars")
    if alphabet is not None and value not in alphabet:
        raise ValueError(f"{field} {value!r} is not in the system's input alphabet")
    return value


def _word(value: object, field: str, alphabet: tuple[str, ...] | None,
          allow_empty: bool) -> tuple[str, ...]:
    if type(value) is not list:
        raise ValueError(f"{field} must be a JSON list of strings")
    if not allow_empty and not value:
        raise ValueError(f"{field} must not be empty")
    if len(value) > MAX_WORD_LENGTH:
        raise ValueError(f"{field} is longer than {MAX_WORD_LENGTH} symbols")
    return tuple(_symbol(item, field, alphabet) for item in value)


def _exact_keys(item: dict, required: set[str], optional: set[str] = frozenset()) -> None:
    keys = set(item)
    missing = required - keys
    extra = keys - required - set(optional)
    if missing:
        raise ValueError(f"missing keys: {sorted(missing)}")
    if extra:
        raise ValueError(f"unexpected keys: {sorted(extra)}")


# ---------------------------------------------------------------------------
# Single-claim parser: turns one JSON object into one typed claim, or raises.
# Input symbols are checked against the system's declared alphabet; output
# symbols are not, because the output alphabet is something Kairo learns.
# ---------------------------------------------------------------------------
def parse_claim(item: object, alphabet: tuple[str, ...] | None = None) -> Claim:
    if type(item) is not dict:
        raise ValueError("each claim must be a JSON object")
    kind = item.get("kind")
    if kind == KIND_OUTPUT:
        _exact_keys(item, {"kind", "inputs", "outputs"})
        inputs = _word(item["inputs"], "inputs", alphabet, allow_empty=False)
        outputs = _word(item["outputs"], "outputs", None, allow_empty=False)
        if len(inputs) != len(outputs):
            raise ValueError("inputs and outputs must have the same length")
        return OutputClaim(inputs, outputs)
    if kind == KIND_EQUIVALENT:
        _exact_keys(item, {"kind", "left", "right"})
        return EquivalenceClaim(_word(item["left"], "left", alphabet, allow_empty=True),
                                _word(item["right"], "right", alphabet, allow_empty=True))
    if kind == KIND_REACHABLE:
        _exact_keys(item, {"kind", "output"}, {"witness"})
        witness = None
        if "witness" in item:
            witness = _word(item["witness"], "witness", alphabet, allow_empty=False)
        return ReachabilityClaim(_symbol(item["output"], "output", None), witness)
    if kind == KIND_NEVER_FOLLOWS:
        _exact_keys(item, {"kind", "input", "output", "position"})
        position = item["position"]
        if position not in NEVER_FOLLOWS_POSITIONS:
            raise ValueError(f"position must be one of {list(NEVER_FOLLOWS_POSITIONS)}")
        return NeverFollowsClaim(_symbol(item["input"], "input", alphabet),
                                 _symbol(item["output"], "output", None), position)
    raise ValueError(f"unknown claim kind {kind!r}; expected one of {list(CLAIM_KINDS)}")


# Exactly one optional ```json ... ``` (or bare ```) fence around the whole text.
_FENCE = re.compile(r"\A\s*```(?:json)?[ \t]*\r?\n(?P<body>.*?)\r?\n?```\s*\Z", re.DOTALL)


# ---------------------------------------------------------------------------
# Strict JSON object construction
# ---------------------------------------------------------------------------
class _DuplicateJSONKeyError(ValueError):
    """Raised when a JSON object repeats a key instead of defining one value."""


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    """Build a JSON object while rejecting ambiguous duplicate keys."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJSONKeyError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result

# Whole-proposal parser. Returns one entry per claim item, in order: either a
# typed claim or a ParseError. A wholly unreadable proposal returns a single
# ParseError with index None. Empty/absent text is also a ParseError, because
# "the proposer said nothing usable" must stay visible to the caller.
# ---------------------------------------------------------------------------
def parse_proposal(raw_text: str | None,
                   alphabet: tuple[str, ...] | None = None) -> list[Claim | ParseError]:
    if raw_text is None or type(raw_text) is not str or not raw_text.strip():
        return [ParseError(None, "proposal text is empty or missing", raw_text)]
    text = raw_text
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group("body")
    try:
        document = json.loads(text, object_pairs_hook=_unique_object)
    except (json.JSONDecodeError, _DuplicateJSONKeyError, RecursionError) as exc:
        return [ParseError(None, f"proposal is not a single JSON document: {exc.msg if hasattr(exc, 'msg') else exc}",
                           raw_text[:2000])]
    if type(document) is not dict or set(document) != {"claims"}:
        return [ParseError(None, 'proposal must be exactly {"claims": [...]}', raw_text[:2000])]
    items = document["claims"]
    if type(items) is not list:
        return [ParseError(None, '"claims" must be a JSON list', raw_text[:2000])]
    if not items:
        return [ParseError(None, '"claims" list is empty', raw_text[:2000])]
    if len(items) > MAX_CLAIMS_PER_PROPOSAL:
        return [ParseError(None, f"more than {MAX_CLAIMS_PER_PROPOSAL} claims in one proposal",
                           raw_text[:2000])]
    parsed: list[Claim | ParseError] = []
    for index, item in enumerate(items):
        try:
            parsed.append(parse_claim(item, alphabet))
        except ValueError as exc:
            parsed.append(ParseError(index, str(exc), item))
    return parsed


# The schema text shown to model-backed proposers so they know the exact format.
CLAIM_SCHEMA_TEXT = """Reply with ONLY one JSON object: {"claims": [ ... ]}. Each claim is one of:
{"kind": "output_for_inputs", "inputs": ["a","b"], "outputs": ["x","y"]}   (same length lists)
{"kind": "equivalent_sequences", "left": ["a"], "right": ["a","a"]}          (states behave identically forever)
{"kind": "output_reachable", "output": "y", "witness": ["a","a"]}            (witness optional)
{"kind": "never_follows", "input": "b", "output": "y", "position": "same_step"}  (or "next_step")
Use only the listed input symbols. No other keys, no prose."""
