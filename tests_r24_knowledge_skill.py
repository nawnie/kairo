"""Offline synthetic tests for Kairo's Kairo-S-gated wiki read skill."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from kairo_assistant.broker import ToolBroker
from kairo_assistant.goal_skill_binding import GoalSkillClaimBinding, KairoGoalSkillBinding
from kairo_assistant.mcp_gateway import McpServerSpec, McpToolBroker
from kairo_assistant.skill_executor import SkillExecutionReceipt, SkillExecutor
from kairo_assistant.task_goal import GoalRequirement, GoalResourceLimits, KairoTaskGoal
from kairo_authority import DpapiProtector, KairoDecisionProvider, KairoKeyCustody, KairoRunStore
from kairo_knowledge import (
    KairoKnowledgeReadCompletionVerifier,
    KairoKnowledgeReadResultVerifier,
    build_one_shot_knowledge_read_contract,
    build_kairo_pi_reader_broker,
    build_kairo_pi_reader_server_spec,
)
from kairo_assistant.mcp_decision import HmacKairoDecisionReceiptVerifier
from kairo_knowledge.skill import PROJECT_ID, SEARCH_TOOL, SOURCE_TOOL


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _contract(server_id: str = "kairo_pi_reader"):
    return build_one_shot_knowledge_read_contract(
        server_identity_sha256="a" * 64,
        search_tool_schema_sha256="b" * 64,
        source_tool_schema_sha256="c" * 64,
        server_id=server_id,
    )


def _mcp_result(request_id: str, tool_name: str, payload: dict, *, server_id: str = "kairo_pi_reader"):
    response = {"isError": False, "content": [{
        "type": "text", "text": json.dumps(payload, ensure_ascii=False),
    }]}
    return {
        "schema": "kairo.mcp-tool-result.v1",
        "request_id": request_id,
        "server_id": server_id,
        "tool_name": tool_name,
        "verified": False,
        "result": response,
    }


def _search_payload(content: str, *, project_id: str = PROJECT_ID, source_id: str = "page-1"):
    return {
        "generation_id": "generation-1",
        "freshness": "fresh",
        "execution_authority": "none",
        "results": [{
            "source_id": source_id,
            "project_id": project_id,
            "sha256": _digest(content),
            "source_content_sha256": _digest(content),
            "title": "Kairo source",
            "line_start": 1,
            "line_end": 2,
            "snippet": content[:200],
            "evidence_state": "reviewed",
            "source_freshness": "fresh",
        }],
    }


def _source_payload(content: str, *, project_id: str = PROJECT_ID,
                    source_id: str = "page-1", claimed_sha256: str | None = None,
                    truncated: bool = False):
    return {
        "generation_id": "generation-1",
        "project_id": project_id,
        "source_id": source_id,
        "title": "Kairo source",
        "content": content,
        "content_truncated": truncated,
        "sha256": claimed_sha256 or _digest(content),
        "source_content_sha256": _digest(content),
        "evidence_state": "reviewed",
        "source_freshness": "fresh",
        "execution_authority": "none",
    }


class KairoPiReaderWiringTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.adapter_script = Path(self.temp_dir.name) / "pi_relay_mcp.py"
        self.adapter_script.write_bytes(b"# reviewed adapter fixture\n")
        self.adapter_sha256 = hashlib.sha256(self.adapter_script.read_bytes()).hexdigest()

    def _server_spec(self, **overrides):
        values = {
            "command": Path(sys.executable),
            "helper_python": Path(sys.executable),
            "adapter_script": self.adapter_script,
            "adapter_script_sha256": self.adapter_sha256,
            "cwd": Path(__file__).resolve().parent,
            "expected_sdk_version": "2.0.0-test-fixture",
            "config_path": r"C:\ProgramData\AESPiRelay\clients\kairo-reader\client.json",
            "config_sha256": "a" * 64,
            "client_sid": "S-1-5-21-1-2-3-1001",
        }
        return build_kairo_pi_reader_server_spec(**(values | overrides))

    def test_server_spec_binds_fixed_origin_and_broker_has_only_two_reads(self):
        spec = self._server_spec()
        self.assertEqual(spec.server_id, "kairo_pi_reader")
        self.assertEqual(spec.args, ("-I", "-B", str(self.adapter_script)))
        self.assertEqual(set(spec.env), {
            "AES_PI_RELAY_CONFIG_PATH", "AES_PI_RELAY_CONFIG_SHA256",
            "AES_PI_RELAY_CONFIG_CLIENT_SID", "AES_PI_RELAY_ADAPTER_SHA256",
        })
        self.assertEqual(spec.env["AES_PI_RELAY_ADAPTER_SHA256"], self.adapter_sha256)
        broker = build_kairo_pi_reader_broker(
            spec,
            decision_receipt_verifier=HmacKairoDecisionReceiptVerifier({"test": b"x" * 32}),
            active_goal_hash_provider=lambda _run: "b" * 64,
            active_observation_hash_provider=lambda _run: "c" * 64,
        )
        self.assertEqual(broker.allowed_tools, frozenset({SEARCH_TOOL, SOURCE_TOOL}))
        self.assertEqual(broker.legacy_transport_tools, frozenset())
        self.assertEqual(broker.max_calls, 2)
        self.assertEqual(broker.max_response_bytes, 256 * 1024)
        self.assertEqual(broker.timeout_seconds, 20.0)

    def test_server_spec_rejects_unpinned_or_escaped_origin_config(self):
        for change in (
            {"config_path": r"C:\ProgramData\AESPiRelay\client.json"},
            {"config_path": r"C:\ProgramData\AESPiRelay\clients\..\client.json"},
            {"config_sha256": "A" * 64},
            {"client_sid": "not-a-sid"},
            {"adapter_script_sha256": "A" * 64},
            {"adapter_script_sha256": "0" * 64},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self._server_spec(**change)

    def test_broker_rejects_unrelated_server_or_incomplete_environment(self):
        spec = self._server_spec(expected_sdk_version="fixture")
        verifier = HmacKairoDecisionReceiptVerifier({"test": b"x" * 32})
        with self.assertRaises(ValueError):
            build_kairo_pi_reader_broker(
                McpServerSpec("other_reader", spec.command, spec.helper_python,
                              env=spec.env, cwd=spec.cwd),
                decision_receipt_verifier=verifier,
                active_goal_hash_provider=lambda _run: "b" * 64,
                active_observation_hash_provider=lambda _run: "c" * 64,
            )

    def test_broker_rejects_adapter_mutated_after_server_spec_creation(self):
        from kairo_assistant import mcp_gateway

        spec = self._server_spec()
        broker = build_kairo_pi_reader_broker(
            spec,
            decision_receipt_verifier=HmacKairoDecisionReceiptVerifier({"test": b"x" * 32}),
            active_goal_hash_provider=lambda _run: "b" * 64,
            active_observation_hash_provider=lambda _run: "c" * 64,
        )
        self.adapter_script.write_bytes(b"# changed after Kairo spec was pinned\n")
        with patch.object(mcp_gateway.subprocess, "run") as launch:
            with self.assertRaisesRegex(PermissionError, "bytes differ from the pinned digest"):
                broker._invoke({"operation": "list_tools", "request_id": "test-identity"})
        launch.assert_not_called()
        with self.assertRaises(ValueError):
            build_kairo_pi_reader_broker(
                McpServerSpec(spec.server_id, spec.command, spec.helper_python,
                              env={"AES_PI_RELAY_CONFIG_PATH": spec.env["AES_PI_RELAY_CONFIG_PATH"]}, cwd=spec.cwd),
                decision_receipt_verifier=HmacKairoDecisionReceiptVerifier({"test": b"x" * 32}),
                active_goal_hash_provider=lambda _run: "b" * 64,
                active_observation_hash_provider=lambda _run: "c" * 64,
            )


class OneShotKnowledgeSkillTests(unittest.TestCase):
    def setUp(self):
        self.contract = _contract()
        self.search_step = self.contract.steps[0]
        self.source_step = self.contract.steps[1].when_true[0]
        self.verifier = KairoKnowledgeReadResultVerifier()
        self.run_id = "skillrun-offline-1"
        self.content = "# Kairo\n\nThe source supports bounded wiki retrieval and citation.\n"

    def search(self, *, request_id: str | None = None, arguments=None, payload=None):
        request_id = request_id or f"{self.run_id}-1"
        arguments = arguments or {"project_id": PROJECT_ID, "query": "bounded wiki retrieval", "limit": 1}
        payload = payload or _search_payload(self.content)
        return self.verifier.verify_tool_result_with_context(
            contract=self.contract,
            step=self.search_step,
            request_id=request_id,
            run_id=self.run_id,
            arguments=arguments,
            prior_outputs={},
            raw_result=_mcp_result(request_id, SEARCH_TOOL, payload),
        )

    def test_contract_is_fixed_to_two_calls_one_project_and_no_feedback(self):
        self.assertEqual(self.contract.skill_id, "kairo.knowledge.one-shot-read")
        self.assertEqual(self.contract.cost_budget.max_tool_calls, 2)
        self.assertEqual(self.search_step.tool_name, SEARCH_TOOL)
        self.assertEqual(self.source_step.tool_name, SOURCE_TOOL)
        self.assertEqual({binding.server_id for binding in self.contract.tool_bindings}, {"kairo_pi_reader"})
        self.assertEqual(len(self.contract.parameters), 1)
        self.assertEqual(self.contract.parameters[0].name, "query")

    def test_query_bounds_are_checked_before_any_run_or_reader_call(self):
        for query in ("", "   ", "x" * 1001):
            with self.subTest(query_length=len(query)):
                with self.assertRaisesRegex(ValueError, "1-1000"):
                    self.verifier.validate_skill_parameters(
                        contract=self.contract, parameters={"query": query})
        self.verifier.validate_skill_parameters(
            contract=self.contract, parameters={"query": "Kairo source"})

    def test_search_then_source_emits_bounded_source_backed_answer(self):
        search_observation = self.search()
        self.assertEqual(search_observation.values["source_id"], "page-1")
        request_id = f"{self.run_id}-2"
        source_observation = self.verifier.verify_tool_result_with_context(
            contract=self.contract,
            step=self.source_step,
            request_id=request_id,
            run_id=self.run_id,
            arguments={"project_id": PROJECT_ID, "source_id": "page-1"},
            prior_outputs={"wiki_search": search_observation.values},
            raw_result=_mcp_result(request_id, SOURCE_TOOL, _source_payload(self.content)),
        )
        answer = self.verifier.take_answer(self.run_id)
        self.assertTrue(answer.retrieval_complete)
        self.assertEqual(answer.sources[0].source_id, "page-1")
        self.assertTrue(answer.segments)
        self.assertEqual(source_observation.values["execution_authority"], "none")
        self.assertLessEqual(answer.context_bytes, 12000)

    def test_rejects_wrong_run_project_and_tool_envelope(self):
        with self.assertRaisesRegex(PermissionError, "bound to its Kairo skill run"):
            self.search(request_id="another-run-1")
        with self.assertRaisesRegex(PermissionError, "fixed Kairo project"):
            self.search(arguments={"project_id": "other-project", "query": "wiki", "limit": 1})
        request_id = f"{self.run_id}-1"
        raw = _mcp_result(request_id, "pi_relay_write", _search_payload(self.content))
        with self.assertRaisesRegex(PermissionError, "authorized step"):
            self.verifier.verify_tool_result_with_context(
                contract=self.contract, step=self.search_step, request_id=request_id,
                run_id=self.run_id,
                arguments={"project_id": PROJECT_ID, "query": "wiki", "limit": 1},
                prior_outputs={}, raw_result=raw,
            )

    def test_source_must_match_search_selection(self):
        search_observation = self.search()
        request_id = f"{self.run_id}-2"
        with self.assertRaisesRegex(PermissionError, "selected by this run's search"):
            self.verifier.verify_tool_result_with_context(
                contract=self.contract, step=self.source_step, request_id=request_id,
                run_id=self.run_id,
                arguments={"project_id": PROJECT_ID, "source_id": "other-page"},
                prior_outputs={"wiki_search": search_observation.values},
                raw_result=_mcp_result(request_id, SOURCE_TOOL, _source_payload(self.content)),
            )

    def test_source_integrity_truncation_and_byte_limit_fail_closed(self):
        search_observation = self.search()
        request_id = f"{self.run_id}-2"
        base = dict(
            contract=self.contract, step=self.source_step, request_id=request_id,
            run_id=self.run_id,
            arguments={"project_id": PROJECT_ID, "source_id": "page-1"},
            prior_outputs={"wiki_search": search_observation.values},
        )
        bad_hash = _source_payload(self.content, claimed_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.verifier.verify_tool_result_with_context(
                **base, raw_result=_mcp_result(request_id, SOURCE_TOOL, bad_hash))
        truncated = _source_payload(self.content, truncated=True)
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.verifier.verify_tool_result_with_context(
                **base, raw_result=_mcp_result(request_id, SOURCE_TOOL, truncated))
        oversize = "x" * 65537
        oversized_payload = _source_payload(oversize)
        with self.assertRaisesRegex(ValueError, "complete content or its digest"):
            self.verifier.verify_tool_result_with_context(
                **base, raw_result=_mcp_result(request_id, SOURCE_TOOL, oversized_payload))

    def test_search_limit_must_be_integer_one(self):
        with self.assertRaisesRegex(PermissionError, "fixed Kairo project/query bounds"):
            self.search(arguments={"project_id": PROJECT_ID, "query": "wiki", "limit": True})

    def test_empty_search_is_a_valid_bounded_answer_and_releases_run_state(self):
        no_hit_payload = {
            "generation_id": "generation-1",
            "freshness": "stale",
            "execution_authority": "none",
            "results": [],
        }
        observation = self.search(payload=no_hit_payload)
        self.assertFalse(observation.values["has_source"])
        answer = self.verifier.take_answer(self.run_id)
        self.assertEqual(answer.sources, ())
        self.assertEqual(answer.segments, ())
        self.assertTrue(answer.retrieval_complete)
        self.assertFalse(answer.search_selection_complete)
        self.assertNotIn(self.run_id, self.verifier._searches)
        self.assertNotIn(self.run_id, self.verifier._answers)

    def test_missing_and_invalid_kairo_s_receipts_are_denied_before_worker(self):
        class RejectReceipt:
            def verify(self, receipt):
                return False

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command = root / "fixture-command.bin"
            helper = root / "fixture-helper.bin"
            command.write_bytes(b"offline fixture")
            helper.write_bytes(b"offline helper")
            server = McpServerSpec("kairo_pi_reader", command.resolve(), helper.resolve())
            arguments = {"project_id": PROJECT_ID, "query": "wiki", "limit": 1}
            kwargs = dict(
                request_id="skillrun-offline-1-1",
                contract=self.contract,
                step_id="wiki_search",
                arguments=arguments,
                run_id="skillrun-offline-1",
                goal_skill_binding_sha256="d" * 64,
                execution_deadline_monotonic=time.monotonic() + 10,
            )
            no_receipts = McpToolBroker(server, allowed_tools=frozenset({SEARCH_TOOL}))
            with self.assertRaisesRegex(PermissionError, "verification is not configured"):
                no_receipts.authorize_skill_call(**kwargs, receipt=None)
            invalid_receipts = McpToolBroker(
                server, allowed_tools=frozenset({SEARCH_TOOL}),
                decision_receipt_verifier=RejectReceipt(),
                active_goal_hash_provider=lambda _run_id: "e" * 64,
                active_observation_hash_provider=lambda _run_id: "f" * 64,
            )
            with self.assertRaisesRegex(PermissionError, "invalid or untrusted"):
                invalid_receipts.authorize_skill_call(**kwargs, receipt=object())
            self.assertEqual(no_receipts._consumed, set())
            self.assertEqual(invalid_receipts._consumed, set())

    @unittest.skipUnless(sys.platform == "win32", "Kairo authority integration uses DPAPI custody")
    def test_skill_executor_runs_search_and_source_through_signed_kairo_s_permits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            custody = KairoKeyCustody(
                key_directory=root / "keys", protector=DpapiProtector()
            ).open()
            run_store = KairoRunStore(root / "runs")
            authority = KairoDecisionProvider(custody=custody, run_store=run_store)
            command = root / "fixture-command.bin"
            helper = root / "fixture-helper.bin"
            command.write_bytes(b"in-memory worker identity")
            helper.write_bytes(b"in-memory helper identity")
            server = McpServerSpec("kairo_pi_reader", command.resolve(), helper.resolve(),
                                   cwd=root.resolve())
            descriptors = {
                SEARCH_TOOL: {
                    "name": SEARCH_TOOL,
                    "description": "synthetic search",
                    "inputSchema": {"type": "object", "properties": {
                        "project_id": {"type": "string"}, "query": {"type": "string"},
                        "limit": {"type": "integer"},
                    }, "required": ["project_id", "query", "limit"]},
                },
                SOURCE_TOOL: {
                    "name": SOURCE_TOOL,
                    "description": "synthetic source",
                    "inputSchema": {"type": "object", "properties": {
                        "project_id": {"type": "string"}, "source_id": {"type": "string"},
                    }, "required": ["project_id", "source_id"]},
                },
            }
            content = (
                "# Kairo\n\nRetrieved material is checked against its source hash.\n\n"
                "## Unrelated\n\nThis unrelated passage should stay outside the selected context.\n"
            )
            search_response = _mcp_result(
                "placeholder", SEARCH_TOOL, _search_payload(content)
            )["result"]
            source_response = _mcp_result(
                "placeholder", SOURCE_TOOL, _source_payload(content)
            )["result"]
            contract = build_one_shot_knowledge_read_contract(
                server_identity_sha256=server.fingerprint(),
                search_tool_schema_sha256=_digest(json.dumps(
                    descriptors[SEARCH_TOOL], ensure_ascii=False, sort_keys=True,
                    separators=(",", ":"))),
                source_tool_schema_sha256=_digest(json.dumps(
                    descriptors[SOURCE_TOOL], ensure_ascii=False, sort_keys=True,
                    separators=(",", ":"))),
            )
            goal = KairoTaskGoal(
                goal_id="goal.kairo.read.test",
                request_summary="Read bounded Kairo wiki context for a supplied query.",
                desired_outcomes=(GoalRequirement(
                    "bounded_output", "Return bounded, source-bound wiki material.",
                    ("test:desired",)),),
                preservation_constraints=(GoalRequirement(
                    "no_writes", "Do not write wiki or feedback data.",
                    ("test:preserve",)),),
                forbidden_changes=(),
                resource_limits=GoalResourceLimits(
                    max_actions=2, max_cost_units=2, max_duration_seconds=45),
                ambiguity_flags=(),
                user_wording_refs=("test:user-request",),
            )
            goal_binding = KairoGoalSkillBinding.bind(
                goal=goal,
                contract=contract,
                bindings=(
                    GoalSkillClaimBinding("bounded_output", "desired_outcome", "bounded_read"),
                    GoalSkillClaimBinding("no_writes", "preservation_constraint", "read_only"),
                ),
            )
            gateway = McpToolBroker(
                server,
                allowed_tools=frozenset({SEARCH_TOOL, SOURCE_TOOL}),
                legacy_transport_tools=frozenset(),
                max_calls=2,
                timeout_seconds=5,
                decision_receipt_verifier=authority.receipt_verifier(),
                active_goal_hash_provider=authority.active_goal_sha256,
                active_observation_hash_provider=authority.active_observation_sha256,
            )
            gateway.list_tools = lambda **_kwargs: list(descriptors.values())
            worker_calls = []

            def intercept(operation, *, timeout_seconds=None, deadline_monotonic=None):
                del timeout_seconds, deadline_monotonic
                name = operation["tool_name"]
                worker_calls.append((operation["request_id"], name))
                response = search_response if name == SEARCH_TOOL else source_response
                return {
                    "observed_tool_schema_sha256": _digest(json.dumps(
                        descriptors[name], ensure_ascii=False, sort_keys=True,
                        separators=(",", ":"))),
                    "tool_result": response,
                }

            gateway._invoke = intercept
            authority.register_mcp_gateway(gateway)

            result_verifier = KairoKnowledgeReadResultVerifier()
            tool_broker = ToolBroker(root, max_requests=2)
            tool_broker.register_mcp(server.server_id, gateway)
            executor = SkillExecutor(
                decision_authority=authority,
                tool_broker=tool_broker,
                mcp_brokers={server.server_id: gateway},
                result_verifier=result_verifier,
                completion_verifier=KairoKnowledgeReadCompletionVerifier(),
            )
            receipt: SkillExecutionReceipt = executor.execute(
                contract, {"query": "source hash"},
                task_goal=goal, goal_skill_binding=goal_binding,
            )

            self.assertEqual(
                receipt.status, "verified",
                f"{receipt.failure_code}: {receipt.terminal_reason_code}; "
                f"steps={receipt.step_records}; calls={worker_calls}; "
                f"decisions={authority.decision_records(receipt.run_id)}",
            )
            self.assertEqual([name for _, name in worker_calls], [SEARCH_TOOL, SOURCE_TOOL])
            self.assertTrue(all(record.decision_receipt_sha256 for record in receipt.step_records))
            answer = result_verifier.take_answer(receipt.run_id)
            self.assertTrue(answer.retrieval_complete)
            self.assertTrue(answer.segments)
            self.assertFalse(any("Unrelated" in segment.text for segment in answer.segments))


if __name__ == "__main__":
    unittest.main()
