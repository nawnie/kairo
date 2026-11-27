# Kairo knowledge slice

This additive package starts the deterministic knowledge lane without changing
Kairo's research experiments or execution authority.

`build_host_pi_knowledge_runner()` composes `KairoKnowledgeRunner` with the
existing `PiMcpReaderClient` and `PiReadOnlyAdapter`. It requires a host-owned
`McpToolCaller` and an immutable trusted project grant. Its wrapper forwards
only `pi_relay_status`, `pi_relay_search`, and `pi_relay_source`; search/source
must name a project inside that grant. The wrapped caller must already enforce
the active host task and Core authorization. This package does not open a
connection, read credentials, issue Kairo permits, or widen the grant.

## Kairo-S one-shot skill path

`build_one_shot_knowledge_read_contract()` creates a two-step, fixed
`kairo-research` read: search for at most one source, then fetch only the source
selected by that search. It is intended to run through the existing
`SkillExecutor`, `KairoDecisionProvider`, and `McpToolBroker`. The executor
requests a fresh Kairo-S decision for each of the two calls; the result verifier
also checks the query length before the run begins, then checks each broker
envelope and binds the source response to this run's search,
verifies the indexed body hash and generation, then applies Kairo's bounded
Markdown splitter. The run observation contains selected segments and source
hashes rather than the complete source body. `KairoKnowledgeReadResultVerifier`
keeps the returned `KairoWikiAnswer` in request-local memory until
`take_answer(run_id)` is called; call `discard_run(run_id)` if a run is abandoned
or fails before answer consumption. Pair it with a separate
`KairoKnowledgeReadCompletionVerifier` instance for the contract's independent
completion gate. The verifier confirms the exact read-only steps, decision
receipts, source binding, and context byte limits; it does not establish the
truth of claims inside the wiki. No feedback ledger is enabled on this path.

The host must provide a registered reader server with the two exact tool
schemas, a Kairo decision authority, and a project grant for `kairo-research`.
Configure its `McpToolBroker` allowlist to only `pi_relay_search` and
`pi_relay_source`, set `legacy_transport_tools=frozenset()`, and set
`max_calls=2`; pass the observed server identity and schema SHA-256 values into
the contract builder. Keep the host's approved worker timeout and bounded
response-byte policy. The contract's fixed project is an additional scope
check, not an enrollment or Pi grant. E02/E07 origin enrollment and project
grant are still unresolved prerequisites and are deliberately not provisioned
by this package. No caller, credential, transport, service, or Pi configuration
is wired or exercised here.

Synthetic tests cover the fixed two-call contract, source selection binding,
wrong run/project/tool rejection, missing or invalid Kairo-S receipts, truncated
and oversized source bodies, digest mismatch, and the successful
search-fetch-split path. They do not demonstrate a live Pi read, enrollment,
or host integration.

The adapter has no import, write, arbitrary URL, filesystem, or shell operation.
It checks project identity, generation consistency, complete source content,
and the indexed-content SHA-256. The upstream wiki digest is kept as separate
provenance because it may differ from the Pi's indexed body.

The runner reads at most four unique sources and 256 KiB total to verify and
split them. It does not return whole documents to Kairo: it returns source
metadata and at most six query-matched Markdown segments, each no larger than
3,000 UTF-8 bytes, with a combined text budget of 12,000 bytes and at most two
segments per source. Segments retain heading paths, line bounds, source IDs and
hashes. Heading-like text inside fenced code is not parsed as a heading.
Oversize code blocks are split at the same byte limit. Lexical matching
is deterministic and may miss semantic matches; no query match means no text
segment is returned. Qu's search endpoint returns top-k results without a
continuation cursor, so `search_selection_complete` remains false even when
every unique returned source was retrieved and verified. Snapshot freshness
remains explicit.

`explain_connection()` operates only on an explicitly supplied typed
`EvidenceSnapshot`. It follows directed, typed, reviewed relations within the
query's project, environment, version, time, hop, node, and edge limits. It does
not parse prose into facts or relationships. A route is a cited navigation
path, not causation, truth outside the snapshot, or permission to act.

No persistent Kairo host caller or Kairo service is wired here yet. The current
Pi plan says the registered Core reader uses a shared `jarvis-reader` credential
and does not propagate per-agent identity. Do not launch the Pi stdio adapter
from Kairo with Jarvis's credential. A Core-hosted caller must bind the active
task run and exact `kairo-research` project grant. A direct Kairo-origin reader
requires its own E07 enrollment, origin-owned credential, and explicit project
grant. The existing `McpToolBroker` also requires a real Kairo-S skill decision
for non-legacy MCP calls; this factory does not bypass that gate. No Kairo
service, scheduler, collector, local-board exporter, or Pi configuration was
changed by this package. Model-weight training and model inference are outside
this slice.

`feedback.py` implements an append-only SQLite sidecar for retrieval points.
When a `SQLiteFeedbackLedger` is injected, each fully read and hash-verified
source adds +1 to its exact node and any explicitly supplied lane targets. An
explicit relevant/irrelevant label adds +1/-1 to those same targets; no label
means no relevance adjustment. Event IDs make retries idempotent, and a label
cannot affect a node or lane absent from that retrieval's use receipt. Future
top-k results are stably reordered by node points; lane points remain separate
for lane-level ranking. Kairo does not write Atlas's database.

For these tasks, the point events are the only training signal: this is
deterministic retrieval scoring, not model-weight training or recursive
self-improvement. The tests use synthetic documents and the saved published
wiki snapshot offline. They do not establish relevance quality on a fresh Qu
snapshot or prove the host-owned Pi MCP caller is wired.
