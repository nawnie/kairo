"""Kairo-S-gated, one-shot wiki retrieval skill and result verifier."""

from __future__ import annotations

from dataclasses import asdict, replace
import hashlib
import json
import re
import threading
from typing import Any, Mapping

from kairo_assistant.skill_contract import (
    ArgumentBinding,
    BranchStep,
    CostBudget,
    IndependentVerification,
    KnowledgeClaim,
    Predicate,
    SkillContract,
    SkillOrigin,
    SkillParameter,
    ToolBinding,
    ToolCallStep,
    ValueRef,
)
from kairo_assistant.skill_executor import (
    SkillStepAudit,
    SkillVerificationVerdict,
    VerifiedStepObservation,
)

from .reader import McpToolCaller, PiMcpReaderClient, PiReadOnlyAdapter, PiSearchResult
from .runner import KairoKnowledgeRunner, KairoWikiAnswer


PROJECT_ID = "kairo-research"
READER_SERVER_ID = "kairo_pi_reader"
SEARCH_TOOL = "pi_relay_search"
SOURCE_TOOL = "pi_relay_source"


def build_one_shot_knowledge_read_contract(
    *,
    server_identity_sha256: str,
    search_tool_schema_sha256: str,
    source_tool_schema_sha256: str,
    server_id: str = READER_SERVER_ID,
) -> SkillContract:
    """Build a two-call, fixed-project skill for one verified Kairo source.

    The active `SkillExecutor` supplies per-step Kairo-S decisions and broker
    permits. The Pi `McpToolBroker` must allow only the two read tools and bind
    these exact server/schema hashes. The project is intentionally not a user
    parameter; host enrollment must grant `kairo-research` separately.
    """
    search_step = ToolCallStep(
        "wiki_search",
        server_id,
        SEARCH_TOOL,
        (
            ArgumentBinding("project_id", literal_json=json.dumps(PROJECT_ID)),
            ArgumentBinding("query", source=ValueRef(kind="parameter", name="query")),
            ArgumentBinding("limit", literal_json="1"),
        ),
        cost_units=1,
        max_duration_seconds=20,
    )
    source_step = ToolCallStep(
        "wiki_source",
        server_id,
        SOURCE_TOOL,
        (
            ArgumentBinding("project_id", literal_json=json.dumps(PROJECT_ID)),
            ArgumentBinding(
                "source_id",
                source=ValueRef(kind="step_output", step_id="wiki_search", path=("source_id",)),
            ),
        ),
        cost_units=1,
        max_duration_seconds=20,
    )
    has_source = Predicate(
        ValueRef(kind="step_output", step_id="wiki_search", path=("has_source",)),
        "truthy",
    )
    output_exists = Predicate(
        ValueRef(kind="step_output", step_id="wiki_search", path=("generation_id",)),
        "exists",
    )
    return SkillContract(
        skill_id="kairo.knowledge.one-shot-read",
        version="v1",
        parameters=(SkillParameter("query", "string"),),
        preconditions=(KnowledgeClaim(
            "query_nonempty",
            "The typed wiki query is present.",
            Predicate(ValueRef(kind="parameter", name="query"), "truthy"),
        ),),
        tool_bindings=(
            ToolBinding(server_id, SEARCH_TOOL, server_identity_sha256, search_tool_schema_sha256),
            ToolBinding(server_id, SOURCE_TOOL, server_identity_sha256, source_tool_schema_sha256),
        ),
        steps=(
            search_step,
            BranchStep("wiki_source_if_found", has_source, (source_step,), ()),
        ),
        effects=(KnowledgeClaim("bounded_read", "Return bounded, source-bound wiki material.", output_exists),),
        non_effects=(KnowledgeClaim("read_only", "Do not write wiki or feedback data.", output_exists),),
        protected_state=("Pi wiki records", "Kairo feedback ledger"),
        allowed_side_effects=(),
        cost_budget=CostBudget(
            max_tool_calls=2,
            max_cost_units=2,
            cost_unit_name="reader_call",
            max_duration_seconds=45,
        ),
        verification=IndependentVerification(
            "kairo.knowledge.read-verifier",
            ("bounded_read", "read_only"),
        ),
        evidence=(),
        origin=SkillOrigin(kind="authored", source_refs=("kairo_knowledge/skill.py",)),
    )


class _CapturedMcpToolCaller:
    def __init__(self, tool_name: str, response: Mapping[str, object]):
        self.tool_name = tool_name
        self.response = response

    def call_tool(self, name: str, arguments: Mapping[str, object]) -> Mapping[str, object]:
        del arguments
        if name != self.tool_name:
            raise PermissionError("tool result does not match the requested Pi operation")
        return self.response


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _answer_json(answer: KairoWikiAnswer) -> dict[str, Any]:
    # Round-trip through JSON to guarantee the run store receives only JSON values.
    return json.loads(json.dumps(asdict(answer), ensure_ascii=False, allow_nan=False))


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


class KairoKnowledgeReadCompletionVerifier:
    """Check only the one-shot read contract's bounded retrieval postconditions."""

    verifier_id = "kairo.knowledge.read-verifier"

    def verify_completion(
        self,
        *,
        run_id: str,
        task_goal,
        goal_skill_binding,
        contract,
        goal_sha256: str,
        goal_skill_binding_sha256: str,
        outputs: Mapping[str, Mapping[str, Any]],
        step_records: tuple[SkillStepAudit, ...],
    ) -> SkillVerificationVerdict:
        del task_goal, goal_skill_binding
        if (contract.skill_id != "kairo.knowledge.one-shot-read"
                or contract.version != "v1"
                or contract.verification.verifier_id != self.verifier_id
                or not contract.verification.independent
                or contract.allowed_side_effects
                or contract.cost_budget.max_tool_calls != 2
                or contract.cost_budget.max_cost_units != 2
                or {claim.claim_id for claim in contract.effects} != {"bounded_read"}
                or {claim.claim_id for claim in contract.non_effects} != {"read_only"}
                or len(contract.tool_bindings) != 2
                or {binding.server_id for binding in contract.tool_bindings} != {READER_SERVER_ID}
                or {binding.tool_name for binding in contract.tool_bindings} != {SEARCH_TOOL, SOURCE_TOOL}):
            raise PermissionError("completion contract is outside the fixed read-only skill")
        if not isinstance(outputs, Mapping) or not isinstance(step_records, tuple):
            raise ValueError("completion evidence is malformed")
        search = outputs.get("wiki_search")
        if not isinstance(search, Mapping):
            raise ValueError("completed read has no verified search observation")
        generation_id = search.get("generation_id")
        if (not isinstance(generation_id, str) or not generation_id
                or search.get("execution_authority") != "none"
                or search.get("index_freshness") not in {"fresh", "stale", "unknown"}
                or not _is_sha256(search.get("query_sha256"))
                or type(search.get("has_source")) is not bool):
            raise ValueError("search observation is not a valid bounded Pi result")

        expected_tools = [SEARCH_TOOL]
        if search["has_source"]:
            if (search.get("source_count") != 1
                    or not isinstance(search.get("source_id"), str)
                    or not search["source_id"]
                    or not _is_sha256(search.get("source_sha256"))):
                raise ValueError("selected search hit is missing its source identity")
            expected_tools.append(SOURCE_TOOL)
            source = outputs.get("wiki_source")
            if not isinstance(source, Mapping):
                raise ValueError("selected source has no verified source observation")
            answer = source.get("answer")
            if (source.get("execution_authority") != "none"
                    or source.get("retrieval_complete") is not True
                    or source.get("generation_id") != generation_id
                    or source.get("source_count") != 1
                    or not isinstance(answer, Mapping)
                    or answer.get("project_id") != PROJECT_ID
                    or answer.get("retrieval_id") != run_id
                    or answer.get("generation_id") != generation_id
                    or answer.get("retrieval_complete") is not True):
                raise ValueError("source observation is not a complete one-source Kairo answer")
            sources = answer.get("sources")
            segments = source.get("segments")
            retrieved_bytes = source.get("retrieved_bytes")
            context_bytes = source.get("context_bytes")
            if (not isinstance(sources, list) or len(sources) != 1
                    or not isinstance(sources[0], Mapping)
                    or sources[0].get("project_id") != PROJECT_ID
                    or sources[0].get("source_id") != search["source_id"]
                    or sources[0].get("content_sha256") != search["source_sha256"]
                    or "content" in sources[0]
                    or not isinstance(segments, list) or len(segments) > 6
                    or not isinstance(retrieved_bytes, int) or isinstance(retrieved_bytes, bool)
                    or not 0 <= retrieved_bytes <= 65536
                    or not isinstance(context_bytes, int) or isinstance(context_bytes, bool)
                    or not 0 <= context_bytes <= 12000):
                raise ValueError("source observation exceeds or escapes Kairo's evidence bounds")
            text_bytes = 0
            for segment in segments:
                if not isinstance(segment, Mapping) or not isinstance(segment.get("text"), str):
                    raise ValueError("selected Kairo segment is malformed")
                text_bytes += len(segment["text"].encode("utf-8"))
            if text_bytes != context_bytes:
                raise ValueError("selected segment byte count does not match its observation")
        else:
            if search.get("source_count") != 0 or search.get("source_id") is not None:
                raise ValueError("empty search observation has inconsistent source fields")
            if "wiki_source" in outputs:
                raise ValueError("a source step ran despite an empty search result")

        if len(step_records) != len(expected_tools):
            raise ValueError("Kairo run did not execute exactly the expected read steps")
        evidence_refs: list[str] = []
        for record, expected_tool in zip(step_records, expected_tools):
            expected_step = "wiki_search" if expected_tool == SEARCH_TOOL else "wiki_source"
            if (not isinstance(record, SkillStepAudit)
                    or record.step_id != expected_step
                    or record.server_id != READER_SERVER_ID
                    or record.tool_name != expected_tool
                    or record.status != "observed"
                    or not record.decision_receipt_sha256
                    or not record.result_sha256
                    or not record.observation_sha256):
                raise PermissionError("knowledge step record lacks its Kairo-S read receipt")
            evidence_refs.append(f"kairo-run:{run_id}:{record.step_id}:{record.observation_sha256}")

        return SkillVerificationVerdict(
            run_id=run_id,
            contract_sha256=contract.fingerprint(),
            goal_sha256=goal_sha256,
            goal_skill_binding_sha256=goal_skill_binding_sha256,
            verifier_id=self.verifier_id,
            outcome="verified",
            verified_claim_ids=contract.verification.claim_ids,
            evidence_refs=tuple(evidence_refs),
        )


class KairoKnowledgeReadResultVerifier:
    """Validate Pi MCP results and record bounded knowledge output in run observations.

    Instantiate this per `SkillExecutor` request. The search observation contains
    only the selected source pointer and generation; the source observation adds
    the verified Kairo segments and their provenance. `take_answer()` returns the
    same answer after the run and removes the retained result.
    """

    verifier_id = "kairo.knowledge.pi-result-verifier"

    def __init__(self, *, server_id: str = READER_SERVER_ID):
        self.server_id = server_id
        self._searches: dict[str, tuple[str, PiSearchResult]] = {}
        self._answers: dict[str, KairoWikiAnswer] = {}
        self._lock = threading.RLock()

    def validate_skill_parameters(self, *, contract, parameters: Mapping[str, Any]) -> None:
        """Reject out-of-bounds queries before SkillExecutor begins a run or call."""
        if (contract.skill_id != "kairo.knowledge.one-shot-read"
                or contract.version != "v1"):
            raise PermissionError("knowledge result verifier is bound to its one-shot skill")
        if (not isinstance(parameters, Mapping) or set(parameters) != {"query"}
                or not isinstance(parameters.get("query"), str)
                or not parameters["query"].strip() or len(parameters["query"]) > 1000):
            raise ValueError("Kairo wiki query must contain 1-1000 non-whitespace characters")

    def verify_tool_result(self, *, contract, step, request_id, raw_result):
        """Required protocol method; context-aware use is provided below."""
        raise ValueError("knowledge verification requires SkillExecutor run context")

    def verify_tool_result_with_context(
        self,
        *,
        contract,
        step,
        request_id: str,
        run_id: str,
        arguments: Mapping[str, Any],
        prior_outputs: Mapping[str, Mapping[str, Any]],
        raw_result: Mapping[str, Any],
    ) -> VerifiedStepObservation:
        if (contract.skill_id != "kairo.knowledge.one-shot-read"
                or contract.version != "v1"
                or not isinstance(run_id, str)
                or not isinstance(request_id, str)
                or re.fullmatch(re.escape(run_id) + r"-[1-9][0-9]*", request_id) is None):
            raise PermissionError("knowledge result is not bound to its Kairo skill run")
        if not isinstance(arguments, Mapping) or not isinstance(prior_outputs, Mapping):
            raise ValueError("knowledge step context is malformed")
        response = self._unwrap(
            contract=contract,
            step=step,
            request_id=request_id,
            raw_result=raw_result,
        )
        if step.step_id == "wiki_search":
            values = self._verify_search(run_id, step.tool_name, arguments, response)
            refs = (f"pi-search:{values['generation_id']}:kairo-research",)
        elif step.step_id == "wiki_source":
            values = self._verify_source(
                run_id=run_id,
                tool_name=step.tool_name,
                arguments=arguments,
                prior_outputs=prior_outputs,
                response=response,
            )
            answer = values["answer"]
            refs = tuple(
                f"pi-source:{source['source_id']}:{source['content_sha256']}"
                for source in answer["sources"]
            )
        else:
            raise PermissionError("knowledge skill contains an unsupported step")
        if not refs:
            refs = (f"pi-search:{values.get('generation_id', '')}:no-source",)

        raw_hash = hashlib.sha256(_canonical(raw_result)).hexdigest()
        observation = VerifiedStepObservation(
            request_id=request_id,
            step_id=step.step_id,
            verifier_id=self.verifier_id,
            raw_result_sha256=raw_hash,
            values=values,
            evidence_refs=refs,
            observation_sha256="0" * 64,
        )
        return replace(observation, observation_sha256=observation.expected_fingerprint())

    def _unwrap(self, *, contract, step, request_id, raw_result) -> Mapping[str, object]:
        if not isinstance(raw_result, Mapping):
            raise ValueError("Kairo MCP result must be an object")
        if (step.server_id != self.server_id
                or raw_result.get("schema") != "kairo.mcp-tool-result.v1"
                or raw_result.get("request_id") != request_id
                or raw_result.get("server_id") != self.server_id
                or raw_result.get("tool_name") != step.tool_name
                or raw_result.get("verified") is not False):
            raise PermissionError("Kairo broker result does not match this authorized step")
        binding = next((item for item in contract.tool_bindings
                        if item.server_id == step.server_id and item.tool_name == step.tool_name), None)
        if binding is None:
            raise PermissionError("knowledge step has no exact server/tool binding")
        response = raw_result.get("result")
        if not isinstance(response, Mapping):
            raise ValueError("Pi tool result is missing its MCP response envelope")
        return response

    @staticmethod
    def _adapter(tool_name: str, response: Mapping[str, object]) -> PiReadOnlyAdapter:
        return PiReadOnlyAdapter(
            PiMcpReaderClient(_CapturedMcpToolCaller(tool_name, response)),
            authorized_project_ids=frozenset({PROJECT_ID}),
        )

    def _verify_search(
        self,
        run_id: str,
        tool_name: str,
        arguments: Mapping[str, Any],
        response: Mapping[str, object],
    ) -> dict[str, Any]:
        if tool_name != SEARCH_TOOL or set(arguments) != {"project_id", "query", "limit"}:
            raise PermissionError("search arguments do not match the one-shot read contract")
        query = arguments.get("query")
        if (arguments.get("project_id") != PROJECT_ID
                or type(arguments.get("limit")) is not int or arguments.get("limit") != 1
                or not isinstance(query, str) or not query.strip() or len(query) > 1000):
            raise PermissionError("search is outside the fixed Kairo project/query bounds")
        result = self._adapter(SEARCH_TOOL, response).search(
            project_id=PROJECT_ID, query=query, limit=1)
        answer = KairoKnowledgeRunner(self._adapter(SEARCH_TOOL, response), feedback_ledger=None)
        # A no-hit search is a valid empty result and still becomes a run observation.
        empty_answer = answer.answer_from_prefetched(
            project_id=PROJECT_ID,
            query=query,
            result=result,
            documents=(),
            retrieval_id=run_id,
        ) if not result.hits else None
        with self._lock:
            if run_id in self._searches or run_id in self._answers:
                raise PermissionError("knowledge run id is already in use")
            self._searches[run_id] = (query, result)
            if empty_answer is not None:
                self._answers[run_id] = empty_answer
        hit = result.hits[0] if result.hits else None
        return {
            "generation_id": result.generation_id,
            "index_freshness": result.freshness,
            "query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(),
            "has_source": hit is not None,
            "source_id": hit.source_id if hit is not None else None,
            "source_sha256": hit.content_sha256 if hit is not None else None,
            "source_count": 1 if hit is not None else 0,
            "execution_authority": "none",
        }

    def _verify_source(
        self,
        *,
        run_id: str,
        tool_name: str,
        arguments: Mapping[str, Any],
        prior_outputs: Mapping[str, Mapping[str, Any]],
        response: Mapping[str, object],
    ) -> dict[str, Any]:
        if tool_name != SOURCE_TOOL or set(arguments) != {"project_id", "source_id"}:
            raise PermissionError("source arguments do not match the one-shot read contract")
        if arguments.get("project_id") != PROJECT_ID:
            raise PermissionError("source is outside the fixed Kairo project")
        selected = prior_outputs.get("wiki_search")
        if (not isinstance(selected, Mapping) or selected.get("has_source") is not True
                or selected.get("source_id") != arguments.get("source_id")):
            raise PermissionError("source id is not the source selected by this run's search")
        with self._lock:
            search_state = self._searches.get(run_id)
        if search_state is None:
            raise PermissionError("source read has no search observation in this run")
        query, search_result = search_state
        document = self._adapter(SOURCE_TOOL, response).source(
            project_id=PROJECT_ID,
            source_id=str(arguments.get("source_id", "")),
        )
        answer = KairoKnowledgeRunner(
            self._adapter(SOURCE_TOOL, response), feedback_ledger=None
        ).answer_from_prefetched(
            project_id=PROJECT_ID,
            query=query,
            result=search_result,
            documents=(document,),
            retrieval_id=run_id,
        )
        if not answer.retrieval_complete:
            raise ValueError("Kairo could not verify the complete one-source retrieval")
        answer_dict = _answer_json(answer)
        with self._lock:
            self._answers[run_id] = answer
            self._searches.pop(run_id, None)
        return {
            "generation_id": answer.generation_id,
            "index_freshness": answer.index_freshness,
            "retrieval_complete": answer.retrieval_complete,
            "retrieved_bytes": answer.retrieved_bytes,
            "context_bytes": answer.context_bytes,
            "source_count": len(answer.sources),
            "segments": answer_dict["segments"],
            "answer": answer_dict,
            "execution_authority": "none",
        }

    def take_answer(self, run_id: str) -> KairoWikiAnswer:
        with self._lock:
            try:
                answer = self._answers.pop(run_id)
            except KeyError as exc:
                raise KeyError("Kairo knowledge answer is not available for this run") from exc
            self._searches.pop(run_id, None)
            return answer

    def discard_run(self, run_id: str) -> None:
        """Release verifier-local state after a failed or abandoned skill run."""
        with self._lock:
            self._searches.pop(run_id, None)
            self._answers.pop(run_id, None)


