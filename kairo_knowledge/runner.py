"""One bounded Kairo runner operation over Qu's read-only wiki API."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import uuid
from typing import Mapping

from .feedback import FeedbackTarget, RelevanceFeedback, RetrievalUse, SQLiteFeedbackLedger
from .reader import PiReadOnlyAdapter, PiSearchResult, PiSourceDocument
from .segments import WikiSegment, select_relevant_segments, split_markdown


MAX_QUERY_CHARS = 1000
MAX_RESULTS = 4
MAX_SOURCE_BYTES = 65536
MAX_TOTAL_SOURCE_BYTES = 262144
_RETRIEVAL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z")


@dataclass(frozen=True, slots=True)
class KairoWikiSource:
    project_id: str
    source_id: str
    title: str
    content_sha256: str
    source_content_sha256: str | None
    evidence_state: str
    source_freshness: str


@dataclass(frozen=True, slots=True)
class KairoWikiAnswer:
    project_id: str
    retrieval_id: str
    query_sha256: str
    generation_id: str
    index_freshness: str
    sources: tuple[KairoWikiSource, ...]
    segments: tuple[WikiSegment, ...]
    retrieved_bytes: int
    context_bytes: int
    retrieval_complete: bool
    feedback_targets_by_source: tuple[tuple[str, tuple[FeedbackTarget, ...]], ...] = ()
    search_selection_complete: bool = False
    execution_authority: str = "none"


class KairoKnowledgeRunner:
    """Retrieve and rank source-backed wiki material with optional point memory.

    The Pi search API returns a bounded top-k list without a continuation token,
    so ``search_selection_complete`` is always false. ``retrieval_complete``
    says only that every returned hit was read and hash-verified.
    """

    def __init__(self, reader: PiReadOnlyAdapter, feedback_ledger: SQLiteFeedbackLedger | None = None):
        self._reader = reader
        self._feedback_ledger = feedback_ledger

    def search_sources(
        self,
        *,
        project_id: str,
        query: str,
        limit: int = MAX_RESULTS,
        retrieval_id: str | None = None,
        lane_ids_by_source: Mapping[str, tuple[str, ...]] | None = None,
    ) -> KairoWikiAnswer:
        if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_CHARS:
            raise ValueError("query must contain 1-1000 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_RESULTS:
            raise ValueError("limit must be between 1 and 4")

        result = self._reader.search(project_id=project_id, query=query, limit=limit)
        if retrieval_id is None:
            retrieval_id = uuid.uuid4().hex
        if not isinstance(retrieval_id, str) or not _RETRIEVAL_ID.fullmatch(retrieval_id):
            raise ValueError("retrieval_id must be a bounded stable identifier")
        if lane_ids_by_source is None:
            lane_ids_by_source = {}
        if not isinstance(lane_ids_by_source, Mapping):
            raise ValueError("lane_ids_by_source must be a mapping from source IDs to explicit lane IDs")
        # Search returns line-level excerpts and can repeat a source. Retrieve,
        # score, and surface each source node once per request.
        unique_by_id = {}
        for hit in result.hits:
            unique_by_id.setdefault(hit.source_id, hit)
        unique_hits = tuple(unique_by_id.values())
        hit_ids = {hit.source_id for hit in unique_hits}
        if set(lane_ids_by_source) - hit_ids:
            raise ValueError("lane attribution contains a source outside this retrieval")
        documents: list[PiSourceDocument] = []
        feedback_targets: dict[str, tuple[FeedbackTarget, ...]] = {}
        total_bytes = 0
        retrieval_complete = True
        for hit in unique_hits:
            try:
                document = self._reader.source(project_id=project_id, source_id=hit.source_id)
            except ValueError:
                retrieval_complete = False
                break
            body_bytes = len(document.content.encode("utf-8"))
            if document.generation_id != result.generation_id:
                retrieval_complete = False
                break
            if body_bytes > MAX_SOURCE_BYTES:
                retrieval_complete = False
                break
            if (
                document.content_sha256 != hit.content_sha256
                or document.source_content_sha256 != hit.source_content_sha256
            ):
                retrieval_complete = False
                break
            if total_bytes + body_bytes > MAX_TOTAL_SOURCE_BYTES:
                retrieval_complete = False
                break
            documents.append(document)
            lanes = lane_ids_by_source.get(document.source_id, ())
            if not isinstance(lanes, tuple):
                raise ValueError("each lane attribution must be a tuple")
            feedback_targets[document.source_id] = (
                FeedbackTarget("node", document.source_id),
                *(FeedbackTarget("lane", lane_id) for lane_id in lanes),
            )
            total_bytes += body_bytes

        if self._feedback_ledger is not None:
            for document in documents:
                self._feedback_ledger.record_retrieval_use(
                    RetrievalUse(
                        event_id=_stable_event_id(retrieval_id, document.source_id, "usage"),
                        retrieval_id=retrieval_id,
                        project_id=project_id,
                        generation_id=result.generation_id,
                        source_id=document.source_id,
                        source_sha256=document.content_sha256,
                        targets=feedback_targets[document.source_id],
                    )
                )
            original_order = {document.source_id: index for index, document in enumerate(documents)}
            documents.sort(
                key=lambda document: (
                    -self._feedback_ledger.score(
                        project_id=project_id,
                        target=FeedbackTarget("node", document.source_id),
                    ).points,
                    original_order[document.source_id],
                )
            )

        return self._assemble_answer(
            project_id=project_id,
            query=query,
            result=result,
            documents=documents,
            retrieval_id=retrieval_id,
            retrieval_complete=retrieval_complete and len(documents) == len(unique_hits),
            feedback_targets=feedback_targets,
            total_bytes=total_bytes,
        )

    def answer_from_prefetched(
        self,
        *,
        project_id: str,
        query: str,
        result: PiSearchResult,
        documents: tuple[PiSourceDocument, ...],
        retrieval_id: str,
    ) -> KairoWikiAnswer:
        """Assemble an answer from tool results already verified in a Kairo run.

        This path performs no transport calls and no feedback writes. It lets a
        SkillExecutor tool-result verifier reuse Kairo's exact splitter after
        the search and source reads have each passed their own broker permits.
        """
        if self._feedback_ledger is not None:
            raise ValueError("prefetched run results require feedback_ledger=None")
        if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_CHARS:
            raise ValueError("query must contain 1-1000 characters")
        if not isinstance(project_id, str) or not project_id:
            raise ValueError("project_id is required")
        if not isinstance(result, PiSearchResult):
            raise TypeError("prefetched search result must be a validated PiSearchResult")
        if not isinstance(documents, tuple) or any(
                not isinstance(document, PiSourceDocument) for document in documents):
            raise TypeError("prefetched documents must be a tuple of validated source documents")
        if not isinstance(retrieval_id, str) or not _RETRIEVAL_ID.fullmatch(retrieval_id):
            raise ValueError("retrieval_id must be a bounded stable identifier")
        if len(result.hits) > MAX_RESULTS:
            raise ValueError("prefetched search exceeds the Kairo result limit")

        unique_by_id = {}
        for hit in result.hits:
            unique_by_id.setdefault(hit.source_id, hit)
        unique_hits = tuple(unique_by_id.values())
        hits_by_id = {hit.source_id: hit for hit in unique_hits}
        if len(documents) > len(unique_hits):
            raise ValueError("prefetched source count exceeds the search result")

        seen: set[str] = set()
        total_bytes = 0
        for document in documents:
            hit = hits_by_id.get(document.source_id)
            if (document.source_id in seen or hit is None
                    or document.project_id != project_id
                    or document.generation_id != result.generation_id
                    or document.content_sha256 != hit.content_sha256
                    or document.source_content_sha256 != hit.source_content_sha256):
                raise ValueError("prefetched source does not match its verified search hit")
            body_bytes = len(document.content.encode("utf-8"))
            if body_bytes > MAX_SOURCE_BYTES:
                raise ValueError("prefetched source exceeds the per-source byte limit")
            total_bytes += body_bytes
            if total_bytes > MAX_TOTAL_SOURCE_BYTES:
                raise ValueError("prefetched sources exceed the total byte limit")
            seen.add(document.source_id)

        targets = {
            document.source_id: (FeedbackTarget("node", document.source_id),)
            for document in documents
        }
        return self._assemble_answer(
            project_id=project_id,
            query=query,
            result=result,
            documents=documents,
            retrieval_id=retrieval_id,
            retrieval_complete=len(documents) == len(unique_hits),
            feedback_targets=targets,
            total_bytes=total_bytes,
        )

    @staticmethod
    def _assemble_answer(
        *,
        project_id: str,
        query: str,
        result: PiSearchResult,
        documents: list[PiSourceDocument] | tuple[PiSourceDocument, ...],
        retrieval_id: str,
        retrieval_complete: bool,
        feedback_targets: Mapping[str, tuple[FeedbackTarget, ...]],
        total_bytes: int,
    ) -> KairoWikiAnswer:
        all_segments = tuple(
            segment for document in documents for segment in split_markdown(document)
        )
        selected_segments = select_relevant_segments(query, all_segments)
        source_refs = tuple(
            KairoWikiSource(
                project_id=document.project_id,
                source_id=document.source_id,
                title=document.title,
                content_sha256=document.content_sha256,
                source_content_sha256=document.source_content_sha256,
                evidence_state=document.evidence_state,
                source_freshness=document.source_freshness,
            )
            for document in documents
        )
        return KairoWikiAnswer(
            project_id=project_id,
            retrieval_id=retrieval_id,
            query_sha256=hashlib.sha256(query.encode("utf-8")).hexdigest(),
            generation_id=result.generation_id,
            index_freshness=result.freshness,
            sources=source_refs,
            segments=selected_segments,
            retrieved_bytes=total_bytes,
            context_bytes=sum(len(segment.text.encode("utf-8")) for segment in selected_segments),
            retrieval_complete=retrieval_complete,
            feedback_targets_by_source=tuple(feedback_targets.items()),
        )

    def mark_relevance(
        self, *, answer: KairoWikiAnswer, source_id: str, label: str
    ) -> None:
        if self._feedback_ledger is None:
            raise RuntimeError("retrieval feedback requires an enabled Kairo feedback ledger")
        sources = {source.source_id: source for source in answer.sources}
        document = sources.get(source_id)
        if document is None:
            raise ValueError("source_id was not returned in this answer")
        targets = dict(answer.feedback_targets_by_source).get(source_id)
        if not targets:
            raise ValueError("answer has no exact feedback targets for this source")
        if label not in {"relevant", "irrelevant"}:
            raise ValueError("label must be relevant or irrelevant")
        self._feedback_ledger.record_relevance_feedback(
            RelevanceFeedback(
                event_id=_stable_event_id(answer.retrieval_id, source_id, f"relevance:{label}"),
                retrieval_id=answer.retrieval_id,
                project_id=answer.project_id,
                generation_id=answer.generation_id,
                source_id=source_id,
                source_sha256=document.content_sha256,
                label=label,
                targets=targets,
                point_delta=1 if label == "relevant" else -1,
            )
        )


def _stable_event_id(retrieval_id: str, source_id: str, kind: str) -> str:
    payload = f"{retrieval_id}\0{source_id}\0{kind}".encode("utf-8")
    return "evt_" + hashlib.sha256(payload).hexdigest()
