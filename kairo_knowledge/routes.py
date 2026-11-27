"""Deterministic, budgeted navigation over explicitly recorded relations."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime

from .contracts import EvidenceSnapshot, KnowledgeQuery


@dataclass(frozen=True, slots=True)
class EvidencePath:
    node_ids: tuple[str, ...]
    relation_ids: tuple[str, ...]
    source_refs: tuple[tuple[str, str], ...]
    review_states: tuple[str, ...]
    is_shortest_in_examined_view: bool


@dataclass(frozen=True, slots=True)
class KnowledgeResult:
    status: str
    explanation: str
    snapshot_id: str
    generation_id: str
    source_cursor: str
    freshness: str
    path: EvidencePath | None
    complete: bool
    budget_exhausted: bool
    nodes_examined: int
    edges_examined: int


def explain_connection(snapshot: EvidenceSnapshot, query: KnowledgeQuery) -> KnowledgeResult:
    """Return one shortest directed, explicitly documented path if found.

    This is a navigation result, not evidence of causation or a permission to
    execute. No relation type is inferred transitively; callers must explicitly
    permit each type in the query. An incomplete search returns ``unknown``
    rather than claiming that no path exists.
    """
    if query.project_id != snapshot.project_id:
        raise ValueError("query project does not match the supplied snapshot")

    if query.start_id == query.target_id:
        return _result(snapshot, "unknown", "A connection query needs two distinct object IDs.", None, snapshot.complete, False, 1, 0)

    adjacency: dict[str, list] = {}
    for relation in snapshot.relations:
        if relation.relation_type in query.allowed_relation_types and _applies(relation, query):
            adjacency.setdefault(relation.from_id, []).append(relation)
    for edges in adjacency.values():
        edges.sort(key=lambda edge: (edge.to_id, edge.relation_type, edge.relation_id))

    queue = deque([(query.start_id, (query.start_id,), (), (), (), ())])
    nodes_examined = 0
    edges_examined = 0
    budget_exhausted = False
    unreviewed_candidate = None
    fact_by_id = {fact.fact_id: fact for fact in snapshot.facts}
    relation_by_id = {relation.relation_id: relation for relation in snapshot.relations}

    while queue:
        node_id, node_path, relation_path, source_path, source_hash_path, review_path = queue.popleft()
        if nodes_examined >= query.max_nodes:
            budget_exhausted = True
            break
        nodes_examined += 1
        depth = len(relation_path)
        if depth >= query.max_hops:
            continue

        for relation in adjacency.get(node_id, ()):
            if edges_examined >= query.max_edges_examined:
                budget_exhausted = True
                break
            edges_examined += 1
            next_id = relation.to_id
            next_depth = depth + 1
            if next_id in node_path:
                continue
            next_nodes = node_path + (next_id,)
            next_relations = relation_path + (relation.relation_id,)
            next_sources = source_path + (relation.source_id,)
            next_source_hashes = source_hash_path + (relation.source_sha256,)
            next_reviews = review_path + (relation.review_state,)
            if next_id == query.target_id:
                reviewed = all(state == "reviewed" for state in next_reviews)
                path = EvidencePath(
                    node_ids=next_nodes,
                    relation_ids=next_relations,
                    source_refs=tuple(dict.fromkeys(zip(next_sources, next_source_hashes))),
                    review_states=next_reviews,
                    is_shortest_in_examined_view=not budget_exhausted,
                )
                evidence_linked = all(
                    relation_by_id[relation_id].source_id
                    and all(
                        fact_id in fact_by_id
                        and fact_by_id[fact_id].review_state == "reviewed"
                        and _applies(fact_by_id[fact_id], query)
                        for fact_id in relation_by_id[relation_id].supporting_fact_ids
                    )
                    for relation_id in next_relations
                )
                if reviewed and evidence_linked:
                    return _result(snapshot, "supported_in_snapshot", "A reviewed explicit path exists in this snapshot.", path, snapshot.complete and not budget_exhausted, budget_exhausted, nodes_examined, edges_examined)
                if unreviewed_candidate is None:
                    unreviewed_candidate = path
                continue
            if next_depth < query.max_hops:
                queue.append((next_id, next_nodes, next_relations, next_sources, next_source_hashes, next_reviews))
        if budget_exhausted:
            break

    complete = snapshot.complete and not budget_exhausted and not queue
    status = "unknown"
    if unreviewed_candidate is not None:
        explanation = "A path is present, but one or more relations or supporting facts are not reviewed."
        return _result(snapshot, status, explanation, unreviewed_candidate, snapshot.complete and not budget_exhausted, budget_exhausted, nodes_examined, edges_examined)
    explanation = "Search budget exhausted before a complete path check." if budget_exhausted else "No path was found in the supplied snapshot."
    if not snapshot.complete and not budget_exhausted:
        explanation = "No path was found in an incomplete snapshot."
    return _result(snapshot, status, explanation, None, complete, budget_exhausted, nodes_examined, edges_examined)


def _result(snapshot, status, explanation, path, complete, budget_exhausted, nodes_examined, edges_examined):
    return KnowledgeResult(
        status=status,
        explanation=explanation,
        snapshot_id=snapshot.snapshot_id,
        generation_id=snapshot.generation_id,
        source_cursor=snapshot.source_cursor,
        freshness=snapshot.freshness,
        path=path,
        complete=complete,
        budget_exhausted=budget_exhausted,
        nodes_examined=nodes_examined,
        edges_examined=edges_examined,
    )


def _applies(evidence, query: KnowledgeQuery) -> bool:
    if evidence.environment_id is not None and evidence.environment_id != query.environment_id:
        return False
    if evidence.applicable_version is not None and evidence.applicable_version != query.applicable_version:
        return False
    if (evidence.valid_from_utc is not None or evidence.valid_until_utc is not None) and query.as_of_utc is None:
        return False
    if query.as_of_utc is None:
        return True

    as_of = _parse_utc(query.as_of_utc)
    valid_from = _parse_utc(evidence.valid_from_utc) if evidence.valid_from_utc is not None else None
    valid_until = _parse_utc(evidence.valid_until_utc) if evidence.valid_until_utc is not None else None
    return not (valid_from is not None and as_of < valid_from) and not (
        valid_until is not None and as_of >= valid_until
    )


def _parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
