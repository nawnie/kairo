"""Bounded CPU topic-drift proposals; Kairo remains the only truth authority.

The hashing vector is deliberately a lexical semantic-distance *proxy*.  It is
useful for ranking a small, provenance-bound topic graph, but it cannot answer
the brainstorm, execute an action, or update Kairo memory.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import blake2b, sha256
from math import sqrt
import re
from typing import Iterable


_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


@dataclass(frozen=True)
class TopicSource:
    """A supplied, public topic record and its external provenance reference."""

    source_id: str
    text: str
    provenance_ref: str

    def __post_init__(self) -> None:
        if not self.source_id or not self.text.strip() or not self.provenance_ref:
            raise ValueError("topic sources require an id, non-empty text, and provenance")

    @property
    def text_sha256(self) -> str:
        return sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TopicEdge:
    left_id: str
    right_id: str
    similarity: float


class HashingEmbedder:
    """Fixed-size, CPU-only signed feature hashing with no learned weights."""

    def __init__(self, dimensions: int = 256) -> None:
        if dimensions < 8:
            raise ValueError("embedding dimensions must be at least 8")
        self.dimensions = dimensions

    @staticmethod
    def tokens(text: str) -> tuple[str, ...]:
        return tuple(_TOKEN.findall(text.casefold()))

    def embed(self, text: str) -> tuple[float, ...]:
        tokens = self.tokens(text)
        features = list(tokens)
        features.extend(f"{left}:{right}" for left, right in zip(tokens, tokens[1:]))
        vector = [0.0] * self.dimensions
        for feature in features:
            digest = blake2b(feature.encode("utf-8"), digest_size=8,
                             person=b"kairo-med-v1").digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            vector[index] += 1.0 if digest[4] & 1 else -1.0
        magnitude = sqrt(sum(value * value for value in vector))
        return tuple(value / magnitude for value in vector) if magnitude else tuple(vector)

    @staticmethod
    def cosine(left: Iterable[float], right: Iterable[float]) -> float:
        left_values, right_values = tuple(left), tuple(right)
        if len(left_values) != len(right_values):
            raise ValueError("embedding dimensions must match")
        return max(-1.0, min(1.0, sum(a * b for a, b in zip(left_values, right_values))))


class TopicGraph:
    """A deterministic graph of supplied sources; graph edges are not truth claims."""

    def __init__(self, sources: Iterable[TopicSource], embedder: HashingEmbedder | None = None,
                 edge_similarity: float = 0.25) -> None:
        self.sources = tuple(sorted(sources, key=lambda item: item.source_id))
        if len({source.source_id for source in self.sources}) != len(self.sources):
            raise ValueError("topic source ids must be unique")
        if not -1.0 <= edge_similarity <= 1.0:
            raise ValueError("edge similarity must be between -1 and 1")
        self.embedder = embedder or HashingEmbedder()
        self.edge_similarity = edge_similarity
        self._vectors = {source.source_id: self.embedder.embed(source.text)
                         for source in self.sources}

    def edges(self) -> tuple[TopicEdge, ...]:
        edges: list[TopicEdge] = []
        for index, left in enumerate(self.sources):
            for right in self.sources[index + 1:]:
                similarity = self.embedder.cosine(self._vectors[left.source_id],
                                                   self._vectors[right.source_id])
                if similarity >= self.edge_similarity:
                    edges.append(TopicEdge(left.source_id, right.source_id, similarity))
        return tuple(edges)

    def metrics(self) -> dict[str, int | float]:
        edges = self.edges()
        node_ids = {source.source_id for source in self.sources}
        adjacency = {node_id: set() for node_id in node_ids}
        for edge in edges:
            adjacency[edge.left_id].add(edge.right_id)
            adjacency[edge.right_id].add(edge.left_id)
        components = 0
        unseen = set(node_ids)
        while unseen:
            components += 1
            frontier = [unseen.pop()]
            while frontier:
                node_id = frontier.pop()
                newly_seen = adjacency[node_id] & unseen
                unseen -= newly_seen
                frontier.extend(newly_seen)
        possible_edges = len(node_ids) * (len(node_ids) - 1) / 2
        return {"node_count": len(node_ids), "edge_count": len(edges),
                "component_count": components,
                "edge_density": len(edges) / possible_edges if possible_edges else 0.0}


class BrainstormMediator:
    """Ranks drift proposals and fail-closes to Kairo validation or abstention."""

    def __init__(self, graph: TopicGraph, support_distance: float = 0.35,
                 drift_distance: float = 0.65) -> None:
        if not 0.0 <= support_distance < drift_distance <= 2.0:
            raise ValueError("distance thresholds must satisfy 0 <= support < drift <= 2")
        self.graph = graph
        self.support_distance = support_distance
        self.drift_distance = drift_distance

    def assess(self, text: str, candidate_provenance_ref: str) -> dict[str, object]:
        """Return a proposal only; Kairo must separately validate every interpretation."""
        if not candidate_provenance_ref:
            raise ValueError("candidate provenance is required")
        candidate_sha256 = sha256(text.encode("utf-8")).hexdigest()
        vector = self.graph.embedder.embed(text)
        if not any(vector) or not self.graph.sources:
            return {"status": "abstain", "reason": "no comparable topic evidence",
                    "candidate_sha256": candidate_sha256,
                    "candidate_provenance_ref": candidate_provenance_ref,
                    "requires_kairo_validation": True, "can_answer": False,
                    "can_execute": False, "can_mutate_kairo_memory": False}
        ranked = sorted(
            ((self.graph.embedder.cosine(vector, self.graph._vectors[source.source_id]), source)
             for source in self.graph.sources),
            key=lambda item: (-item[0], item[1].source_id),
        )
        similarity, nearest = ranked[0]
        distance = 1.0 - similarity
        label = ("within_topic_proxy" if distance <= self.support_distance else
                 "topic_drift_proxy" if distance >= self.drift_distance else
                 "borderline_proxy")
        return {"status": "proposal", "label": label,
                "semantic_distance_proxy": distance, "nearest_similarity": similarity,
                "nearest_source_id": nearest.source_id,
                "nearest_source_provenance_ref": nearest.provenance_ref,
                "candidate_sha256": candidate_sha256,
                "candidate_provenance_ref": candidate_provenance_ref,
                "embedder": {"kind": "fixed_signed_feature_hashing", "dimensions": self.graph.embedder.dimensions,
                             "learned_weights": False, "cpu_only": True},
                "requires_kairo_validation": True, "can_answer": False,
                "can_execute": False, "can_mutate_kairo_memory": False,
                "graph_metrics": self.graph.metrics()}

    @staticmethod
    def receipt_payload(assessment: dict[str, object]) -> dict[str, object]:
        """Make the proposal boundary explicit for durable run receipts."""
        return {"schema": "kairo.brainstorm-mediator.proposal.v1",
                "assessment": assessment,
                "proposal_is_not_truth": True,
                "kairo_is_canonical_truth_and_validation_authority": True,
                "promotion_authorized": False}
