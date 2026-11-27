"""Kairo model-agnostic verifier gate.

Any proposer (local llama.cpp model, hosted LLM, script, or none) may *propose*
typed claims about a resettable black-box system. Only claims Kairo verifies by
fresh execution, or by a learned model within a declared budget (labeled
model-conditional), are returned as answers. Everything else is refuted with a
fresh-execution counterexample, abstained on with a reason, or reported as a
parse error. Proposer text is kept only as provenance-labeled advisory data.
"""

from .claims import (EquivalenceClaim, NeverFollowsClaim, OutputClaim, ParseError,
                     ReachabilityClaim, parse_claim, parse_proposal)
from .gate import GatedAnswer, VerifierGate
from .proposers import (NullProposer, OpenAICompatibleProposer, Proposal, ProposalRequest,
                        ScriptedProposer)
from .system import BudgetedExecutor, BudgetExhausted, CallableSystem
from .verifier import (ABSTAIN, PARSE_ERROR, REFUTED, VERIFIED, Verdict, Verifier,
                       VerifierConfig)

__all__ = [
    "ABSTAIN", "PARSE_ERROR", "REFUTED", "VERIFIED", "BudgetExhausted", "BudgetedExecutor",
    "CallableSystem", "EquivalenceClaim", "GatedAnswer", "NeverFollowsClaim", "NullProposer",
    "OpenAICompatibleProposer", "OutputClaim", "ParseError", "Proposal", "ProposalRequest",
    "ReachabilityClaim", "ScriptedProposer", "Verdict", "Verifier", "VerifierConfig",
    "VerifierGate", "parse_claim", "parse_proposal",
]
