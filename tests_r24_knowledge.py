"""Synthetic tests for Kairo's Qu wiki graph and point-feedback lane."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from kairo_knowledge import (
    EvidenceFact,
    EvidenceRelation,
    EvidenceSnapshot,
    FeedbackTarget,
    KairoKnowledgeRunner,
    HostPiToolCaller,
    KnowledgeQuery,
    PiReadOnlyAdapter,
    PiSourceDocument,
    SQLiteFeedbackLedger,
    explain_connection,
    build_host_pi_knowledge_runner,
    select_relevant_segments,
    split_markdown,
)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class FakeHostMcpCaller:
    def __init__(self) -> None:
        self.calls = []
        self.content = "## Kairo\nThe wiki update records event 15737df07b19436b98960021d40622b1."

    def call_tool(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "pi_relay_search":
            payload = {
                "generation_id": "generation-1",
                "freshness": "stale",
                "execution_authority": "none",
                "results": [{
                    "source_id": "source-a",
                    "project_id": "kairo-research",
                    "sha256": _sha256(self.content),
                    "source_content_sha256": _sha256(self.content),
                    "title": "Kairo update",
                    "line_start": 1,
                    "line_end": 2,
                    "snippet": self.content,
                    "evidence_state": "reviewed",
                    "source_freshness": "stale",
                }],
            }
        elif name == "pi_relay_source":
            payload = {
                "generation_id": "generation-1",
                "project_id": "kairo-research",
                "source_id": "source-a",
                "title": "Kairo update",
                "content": self.content,
                "sha256": _sha256(self.content),
                "source_content_sha256": _sha256(self.content),
                "content_truncated": False,
                "evidence_state": "reviewed",
                "source_freshness": "stale",
                "execution_authority": "none",
            }
        else:
            raise AssertionError(f"unexpected tool: {name}")
        return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload)}]}


class HostPiToolCallerTests(unittest.TestCase):
    def test_builder_runs_bounded_kairo_reader_with_explicit_project_grant(self):
        caller = FakeHostMcpCaller()
        runner = build_host_pi_knowledge_runner(
            caller,
            authorized_project_ids=frozenset({"kairo-research"}),
            feedback_ledger=None,
        )
        answer = runner.search_sources(
            project_id="kairo-research",
            query="15737df07b19436b98960021d40622b1",
            limit=1,
            retrieval_id="host-reader-test-1",
        )
        self.assertTrue(answer.retrieval_complete)
        self.assertEqual(answer.generation_id, "generation-1")
        self.assertEqual([name for name, _ in caller.calls], ["pi_relay_search", "pi_relay_source"])
        self.assertTrue(all(args["project_id"] == "kairo-research" for _, args in caller.calls))
        self.assertTrue(any("15737df07b19436b98960021d40622b1" in s.text for s in answer.segments))

    def test_builder_rejects_project_outside_grant_before_host_call(self):
        caller = FakeHostMcpCaller()
        runner = build_host_pi_knowledge_runner(
            caller,
            authorized_project_ids=frozenset({"kairo-research"}),
            feedback_ledger=None,
        )
        with self.assertRaises(PermissionError):
            runner.search_sources(project_id="other-project", query="event", limit=1)
        self.assertEqual(caller.calls, [])

    def test_host_caller_rejects_non_reader_tools_before_host_call(self):
        caller = FakeHostMcpCaller()
        scoped = HostPiToolCaller(caller, authorized_project_ids=frozenset({"kairo-research"}))
        with self.assertRaises(PermissionError):
            scoped.call_tool("pi_relay_advise", {})
        self.assertEqual(caller.calls, [])


class FakeWikiClient:
    def __init__(self) -> None:
        self.content = {
            "source-a": "alpha wiki evidence",
            "source-b": "beta wiki evidence",
        }

    def status(self):
        return {
            "generation_id": "generation-1",
            "source_count": 2,
            "indexed_project_ids": ["wiki-project"],
            "freshness": "fresh",
            "snapshot_fetched_at_utc": "2026-10-23T12:00:00Z",
            "execution_authority": "none",
        }

    def search(self, *, project_id, query, limit):
        rows = []
        for source_id, content in self.content.items():
            rows.append(
                {
                    "source_id": source_id,
                    "project_id": project_id,
                    "sha256": _sha256(content),
                    "source_content_sha256": _sha256(content),
                    "title": source_id,
                    "line_start": 1,
                    "line_end": 1,
                    "snippet": content,
                    "evidence_state": "reviewed",
                    "source_freshness": "fresh",
                }
            )
        return {
            "generation_id": "generation-1",
            "freshness": "fresh",
            "execution_authority": "none",
            "results": rows[:limit],
        }

    def source(self, *, project_id, source_id):
        content = self.content[source_id]
        return {
            "generation_id": "generation-1",
            "source_id": source_id,
            "project_id": project_id,
            "title": source_id,
            "content": content,
            "content_truncated": False,
            "sha256": _sha256(content),
            "source_content_sha256": _sha256(content),
            "evidence_state": "reviewed",
            "source_freshness": "fresh",
            "execution_authority": "none",
        }


class KairoKnowledgeTests(unittest.TestCase):
    def test_pi_hashes_distinguish_indexed_content_from_upstream_and_deduplicate_sources(self) -> None:
        content = "indexed page body"
        body_hash = _sha256(content)
        upstream_hash = "f" * 64

        class PiApiShapeClient(FakeWikiClient):
            def search(self, *, project_id, query, limit):
                row = {
                    "source_id": "source-a",
                    "project_id": project_id,
                    "sha256": body_hash,
                    "source_content_sha256": upstream_hash,
                    "title": "source-a",
                    "line_start": 1,
                    "line_end": 1,
                    "snippet": "excerpt",
                    "evidence_state": "published_reference",
                    "source_freshness": "stale",
                }
                return {
                    "generation_id": "generation-1",
                    "freshness": "stale",
                    "execution_authority": "none",
                    "results": [row, {**row, "line_start": 2, "line_end": 2}],
                }

            def source(self, *, project_id, source_id):
                return {
                    "generation_id": "generation-1",
                    "source_id": source_id,
                    "project_id": project_id,
                    "title": source_id,
                    "content": content,
                    "content_truncated": False,
                    "sha256": body_hash,
                    "source_content_sha256": upstream_hash,
                    "evidence_state": "published_reference",
                    "source_freshness": "stale",
                    "execution_authority": "none",
                }

        with tempfile.TemporaryDirectory() as temporary:
            ledger = SQLiteFeedbackLedger(Path(temporary) / "feedback.sqlite")
            reader = PiReadOnlyAdapter(PiApiShapeClient(), frozenset({"wiki-project"}))
            runner = KairoKnowledgeRunner(reader, ledger)
            answer = runner.search_sources(project_id="wiki-project", query="indexed page body")

            self.assertTrue(answer.retrieval_complete)
            self.assertEqual(len(answer.sources), 1)
            self.assertEqual(answer.sources[0].content_sha256, body_hash)
            self.assertEqual(answer.sources[0].source_content_sha256, upstream_hash)
            self.assertFalse(hasattr(answer.sources[0], "content"))
            self.assertEqual(len(answer.segments), 1)
            self.assertEqual(
                ledger.score(
                    project_id="wiki-project", target=FeedbackTarget("node", "source-a")
                ).usage_count,
                1,
            )

    def test_markdown_splits_and_only_returns_query_relevant_bounded_passages(self) -> None:
        content = (
            "# Background\n\nThis section describes unrelated installation history.\n\n"
            "## Retrieval scoring\n\n"
            + ("Kairo retrieval scoring records feedback points and ranks relevant wiki passages. " * 8)
            + "\n\n## Other notes\n\nUnrelated service configuration and hardware details."
        )
        document = PiSourceDocument(
            generation_id="generation-1",
            source_id="page-1",
            project_id="wiki-project",
            title="Kairo design",
            content=content,
            content_sha256=_sha256(content),
            source_content_sha256="c" * 64,
            evidence_state="reviewed",
            source_freshness="fresh",
        )
        chunks = split_markdown(document, max_segment_bytes=128)
        selected = select_relevant_segments(
            "retrieval scoring feedback",
            chunks,
            max_segments=8,
            max_context_bytes=700,
            max_per_source=8,
        )

        self.assertGreater(len(chunks), 3)
        self.assertTrue(selected)
        self.assertTrue(all(len(part.text.encode("utf-8")) <= 128 for part in chunks))
        self.assertTrue(all(len(part.text.encode("utf-8")) <= 700 for part in selected))
        self.assertTrue(all(part.heading_path[-1:] == ("Retrieval scoring",) for part in selected))
        self.assertTrue(all("installation history" not in part.text for part in selected))
        self.assertEqual(select_relevant_segments("unmatched phrase", chunks), ())

    def test_heading_like_lines_inside_fenced_code_do_not_change_section_path(self) -> None:
        content = "# Actual\n\n```md\n## Not a heading\n```\n\nActual section text."
        document = PiSourceDocument(
            generation_id="generation-1",
            source_id="page-code",
            project_id="wiki-project",
            title="Code fence",
            content=content,
            content_sha256=_sha256(content),
            source_content_sha256=None,
            evidence_state="reviewed",
            source_freshness="fresh",
        )
        segments = split_markdown(document)

        self.assertEqual(len(segments), 2)
        self.assertTrue(all(segment.heading_path == ("Actual",) for segment in segments))

    def test_local_source_without_upstream_digest_is_still_verified_by_body_hash(self) -> None:
        class LocalWikiClient(FakeWikiClient):
            def search(self, *, project_id, query, limit):
                content = self.content["source-a"]
                return {
                    "generation_id": "generation-1",
                    "freshness": "stale",
                    "execution_authority": "none",
                    "results": [{
                        "source_id": "source-a",
                        "project_id": project_id,
                        "sha256": _sha256(content),
                        "source_content_sha256": None,
                        "title": "Local updates",
                        "line_start": 1,
                        "line_end": 1,
                        "snippet": content,
                        "evidence_state": "agent_report_unreviewed",
                        "source_freshness": "current",
                    }][:limit],
                }

            def source(self, *, project_id, source_id):
                result = super().source(project_id=project_id, source_id=source_id)
                result["source_content_sha256"] = None
                return result

        runner = KairoKnowledgeRunner(
            PiReadOnlyAdapter(LocalWikiClient(), frozenset({"wiki-project"}))
        )
        answer = runner.search_sources(project_id="wiki-project", query="alpha wiki evidence")

        self.assertTrue(answer.retrieval_complete)
        self.assertEqual(len(answer.sources), 1)
        self.assertIsNone(answer.sources[0].source_content_sha256)
        self.assertTrue(answer.segments)

    def test_mismatched_body_digest_fails_closed(self) -> None:
        class BadDigestClient(FakeWikiClient):
            def source(self, *, project_id, source_id):
                result = super().source(project_id=project_id, source_id=source_id)
                result["sha256"] = "0" * 64
                return result

        reader = PiReadOnlyAdapter(BadDigestClient(), frozenset({"wiki-project"}))
        with self.assertRaisesRegex(ValueError, "content digest mismatch"):
            reader.source(project_id="wiki-project", source_id="source-a")

    def test_reviewed_graph_path_is_returned_with_source_receipt(self) -> None:
        source_hash = "a" * 64
        fact = EvidenceFact(
            fact_id="fact-1",
            project_id="wiki-project",
            subject_id="node-a",
            predicate="references",
            object_id="node-b",
            source_id="page-1",
            source_sha256=source_hash,
            review_state="reviewed",
        )
        relation = EvidenceRelation(
            relation_id="edge-1",
            project_id="wiki-project",
            source_id="page-1",
            source_sha256=source_hash,
            from_id="node-a",
            relation_type="references",
            to_id="node-b",
            review_state="reviewed",
            supporting_fact_ids=("fact-1",),
        )
        snapshot = EvidenceSnapshot(
            snapshot_id="snapshot-1",
            generation_id="generation-1",
            project_id="wiki-project",
            facts=(fact,),
            relations=(relation,),
            complete=True,
            source_cursor="cursor-1",
            freshness="fresh",
            snapshot_fetched_at_utc="2026-10-23T12:00:00Z",
        )
        result = explain_connection(
            snapshot,
            KnowledgeQuery(
                project_id="wiki-project",
                start_id="node-a",
                target_id="node-b",
                allowed_relation_types=("references",),
            ),
        )
        self.assertEqual(result.status, "supported_in_snapshot")
        self.assertEqual(result.path.node_ids, ("node-a", "node-b"))
        self.assertEqual(result.path.source_refs, (("page-1", source_hash),))
        self.assertTrue(result.complete)

    def test_unreviewed_path_does_not_become_supported(self) -> None:
        source_hash = "b" * 64
        relation = EvidenceRelation(
            relation_id="edge-2",
            project_id="wiki-project",
            source_id="page-2",
            source_sha256=source_hash,
            from_id="node-a",
            relation_type="supports",
            to_id="node-b",
            review_state="unreviewed",
        )
        snapshot = EvidenceSnapshot(
            snapshot_id="snapshot-2",
            generation_id="generation-1",
            project_id="wiki-project",
            facts=(),
            relations=(relation,),
            complete=True,
            source_cursor="cursor-2",
            freshness="fresh",
            snapshot_fetched_at_utc="2026-10-23T12:00:00Z",
        )
        result = explain_connection(
            snapshot,
            KnowledgeQuery(
                project_id="wiki-project",
                start_id="node-a",
                target_id="node-b",
                allowed_relation_types=("supports",),
            ),
        )
        self.assertEqual(result.status, "unknown")
        self.assertIsNotNone(result.path)
        self.assertTrue(result.complete)

    def test_feedback_training_persists_and_improves_holdout_order(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "feedback.sqlite"
            ledger = SQLiteFeedbackLedger(database)
            reader = PiReadOnlyAdapter(FakeWikiClient(), frozenset({"wiki-project"}))
            runner = KairoKnowledgeRunner(reader, ledger)
            first = runner.search_sources(
                project_id="wiki-project",
                query="wiki evidence",
                retrieval_id="retrieval-1",
                lane_ids_by_source={"source-a": ("lane-a",)},
            )

            self.assertTrue(first.retrieval_complete)
            self.assertFalse(first.search_selection_complete)
            self.assertEqual([source.source_id for source in first.sources], ["source-a", "source-b"])
            self.assertTrue(first.segments)
            self.assertLessEqual(first.context_bytes, 12000)
            self.assertFalse(hasattr(first.sources[0], "content"))
            node_a = FeedbackTarget("node", "source-a")
            node_b = FeedbackTarget("node", "source-b")
            lane_a = FeedbackTarget("lane", "lane-a")
            self.assertEqual(ledger.score(project_id="wiki-project", target=node_a).points, 1)
            self.assertEqual(ledger.score(project_id="wiki-project", target=lane_a).points, 1)
            self.assertEqual(ledger.score(project_id="other-project", target=node_a).points, 0)

            runner.mark_relevance(answer=first, source_id="source-a", label="irrelevant")
            runner.mark_relevance(answer=first, source_id="source-a", label="irrelevant")
            self.assertEqual(ledger.score(project_id="wiki-project", target=node_a).points, 0)
            self.assertEqual(ledger.score(project_id="wiki-project", target=lane_a).points, 0)
            self.assertEqual(ledger.score(project_id="wiki-project", target=node_a).irrelevant_count, 1)
            self.assertEqual(ledger.score(project_id="wiki-project", target=node_b).points, 1)

            # Reopen the durable ledger as a new runner would after a restart.
            ledger = SQLiteFeedbackLedger(database)
            runner = KairoKnowledgeRunner(reader, ledger)
            second = runner.search_sources(
                project_id="wiki-project",
                query="wiki evidence",
                retrieval_id="retrieval-2",
                lane_ids_by_source={"source-a": ("lane-a",)},
            )
            self.assertEqual([source.source_id for source in second.sources], ["source-b", "source-a"])

    def test_feedback_cannot_penalize_target_not_in_retrieval_trace(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            ledger = SQLiteFeedbackLedger(Path(temporary) / "feedback.sqlite")
            reader = PiReadOnlyAdapter(FakeWikiClient(), frozenset({"wiki-project"}))
            runner = KairoKnowledgeRunner(reader, ledger)
            answer = runner.search_sources(
                project_id="wiki-project", query="wiki", retrieval_id="retrieval-3"
            )
            with self.assertRaises(ValueError):
                from kairo_knowledge.feedback import RelevanceFeedback

                ledger.record_relevance_feedback(
                    RelevanceFeedback(
                        event_id="feedback-1",
                        retrieval_id=answer.retrieval_id,
                        project_id="wiki-project",
                        generation_id=answer.generation_id,
                        source_id="source-a",
                        source_sha256=_sha256("alpha wiki evidence"),
                        label="irrelevant",
                        targets=(FeedbackTarget("lane", "unrelated-lane"),),
                        point_delta=-1,
                    )
                )


if __name__ == "__main__":
    unittest.main()
