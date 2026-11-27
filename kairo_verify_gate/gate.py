"""The gate: the only path by which any proposer's claim can become an answer.

``VerifierGate.ask(question)`` does four things, in order:

1. asks the configured proposer (or none) for claims, passing only public context;
2. parses the raw text strictly (malformed items become PARSE_ERROR verdicts);
3. sends every parsed claim to Kairo's verifier (fresh execution / learning);
4. returns a ``GatedAnswer`` whose ``answer`` contains ONLY verified statements.

The proposer's raw text is kept on the result under ``advisory`` with its
provenance and hash, explicitly labeled unverified. It is never merged into the
answer. If nothing is verified, the gate abstains.

``VerifierGate.check_claims(text)`` runs steps 2-4 on claim text supplied
directly by Kairo or an operator, which is how the gate works in no-model mode.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from hashlib import sha256

from .claims import parse_proposal
from .proposers import NullProposer, Proposal, ProposalRequest, Proposer
from .verifier import ABSTAIN, PARSE_ERROR, REFUTED, VERIFIED, Verdict, Verifier, VerifierConfig

ADVISORY_LABEL = "advisory-unverified: proposer output, not Kairo truth"


@dataclass
class GatedAnswer:
    """What Kairo returns. Only ``answer`` carries content Kairo stands behind."""

    question: str
    status: str                       # "answered" | "abstained" | "no_proposal"
    answer: list[dict]                # verified statements only (with basis labels)
    verdicts: list[dict]              # every verdict, including refutations and parse errors
    counts: dict
    advisory: dict                    # proposer raw text + provenance, labeled unverified
    abstain_reason: str | None = None
    created_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return asdict(self)


class VerifierGate:
    def __init__(self, system, proposer: Proposer | None = None,
                 config: VerifierConfig | None = None, observations: tuple[dict, ...] = ()) -> None:
        self.system = system
        self.proposer = proposer or NullProposer()
        self.verifier = Verifier(system, config)
        # Public traces Kairo is willing to show a proposer. Evaluator truth never goes here.
        self.observations = tuple(observations)

    # This block turns proposal text into verdicts and packages the gated result.
    def _gate(self, question: str, proposal: Proposal) -> GatedAnswer:
        advisory = {"label": ADVISORY_LABEL, "proposer_id": proposal.proposer_id,
                    "raw_text": proposal.raw_text,
                    "raw_text_sha256": (sha256(proposal.raw_text.encode("utf-8")).hexdigest()
                                        if isinstance(proposal.raw_text, str) else None),
                    "proposer_error": proposal.error, "metadata": proposal.metadata}
        if proposal.raw_text is None:
            reason = ("no proposer is configured and Kairo does not invent claims"
                      if isinstance(self.proposer, NullProposer) and proposal.error is None
                      else f"proposer returned no text ({proposal.error or 'no reply'})")
            return GatedAnswer(question, "no_proposal", [], [], self._counts([]), advisory,
                               abstain_reason=reason)
        items = parse_proposal(proposal.raw_text, tuple(self.system.alphabet))
        verdicts = self.verifier.check_all(items)
        answer = [{"statement": v.statement, "basis": v.basis, "claim": v.claim,
                   "model_conditional": v.basis == "model_conditional"}
                  for v in verdicts if v.verdict == VERIFIED]
        status = "answered" if answer else "abstained"
        reason = None if answer else "no proposed claim was verified"
        return GatedAnswer(question, status, answer, [v.to_dict() for v in verdicts],
                           self._counts(verdicts), advisory, abstain_reason=reason)

    @staticmethod
    def _counts(verdicts: list[Verdict]) -> dict:
        counts = {VERIFIED: 0, REFUTED: 0, ABSTAIN: 0, PARSE_ERROR: 0}
        for v in verdicts:
            counts[v.verdict] += 1
        counts["model_conditional_verified"] = sum(
            1 for v in verdicts if v.verdict == VERIFIED and v.basis == "model_conditional")
        return counts

    def ask(self, question: str) -> GatedAnswer:
        request = ProposalRequest(question, getattr(self.system, "name", "unnamed-system"),
                                  tuple(self.system.alphabet), self.observations)
        try:
            proposal = self.proposer.propose(request)
        except Exception as exc:  # a broken proposer must never break Kairo
            proposal = Proposal(getattr(self.proposer, "proposer_id", "unknown"), None,
                                error=f"proposer raised {type(exc).__name__}")
        return self._gate(question, proposal)

    def check_claims(self, claim_text: str, source: str = "kairo-direct") -> GatedAnswer:
        """No-model mode: verify claim text supplied directly, with the same rules."""
        return self._gate(f"[direct claims from {source}]", Proposal(source, claim_text))
