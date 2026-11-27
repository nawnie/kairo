"""Receipt-backed R23 comparison; preserve cost and retrospective-design limits."""
import json
from pathlib import Path
from kairo_r12.benchmark import sha

ROOT=Path(__file__).resolve().parent
load=lambda n:json.loads((ROOT/n).read_text())


def main():
    receipt=load('verification/R23_RECEIPT.json');audit=load('verification/R23_AUDIT.json')
    assert receipt['passed'] and not receipt['goal_achieved'] and receipt['fresh_process_audit']==audit
    assert all(sha(ROOT/n)==v for n,v in receipt['source_sha256'].items())
    policies={p:load(f'results/r23/{p}/SUMMARY.json') for p in ('retain','random_challenges','plan_challenges')}
    assert [s['queries'] for s in policies.values()]==[2851,2895,3082]
    assert [s['exact_models'] for s in policies.values()]==[2,2,4]
    assert all(s['successes']==4 and s['execution_actions']==24 for s in policies.values())
    for p in (ROOT/'results/r23').glob('*/*/EVALUATION.json'):
        evaluation=json.loads(p.read_text());assert evaluation['complete'] and evaluation['states']==9
    assert all(r['matched'] for r in audit['challenge_budget_comparison'])
    source=load('datasets/r23/HISTORICAL_COSTS.json');assert source['queries']==1027 and source['input_symbols']==9231
    repaired=load('results/r23/plan_challenges/A/RESULT.json')
    assert len(repaired['mismatching_words'])==1 and repaired['repair']['queries']==690
    assert len(repaired['base']['retained']['model']['transitions'])==8 and len(repaired['retained']['model']['transitions'])==9
    totals={p:{'fresh_queries':s['queries'],'historical_plus_fresh_queries':s['queries']+source['queries'],
        'fresh_symbols':s['input_symbols'],'historical_plus_fresh_symbols':s['input_symbols']+source['input_symbols']}
        for p,s in policies.items()}
    review={'passed':True,'goal_achieved':False,'totals':totals,'extra_queries_vs_retain':231,
        'extra_queries_vs_random':187,'extra_symbols_vs_random':19,'known_retrospective_failure':True,
        'all_challenge_budget_lengths_matched':True,'source_history_charged_once_per_policy':source,
        'receipt_sha256':sha(ROOT/'verification/R23_RECEIPT.json')}
    (ROOT/'verification/R23_REVIEW.json').write_text(json.dumps(review,indent=2)+'\n')
    c=audit['counts']
    report=f'''# Kairo R23: find and repair an error after succeeding

Verified local checkpoint, 2026-09-08. The full intelligence objective remains
active and unproven. Physical authority:
`D:\\Codex-Projects\\Desktop\\Active Projects\\Research\\Kairo`.

Kairo now challenges alternatives to a workflow it has successfully executed.
One fresh experiment contradicted its retained model; it used that observation
to reacquire an improved model, then carried the correction to new input data.
The challenge policy ends with **four exact fixed-adapter models out of four**,
versus **two out of four** for both retention-only and matched random controls.
All three policies produce all four correct actual CSV reports.

The tradeoff is explicit: plan challenges cost **231 more queries than retention**
and **187 more than random challenges** across the sequence. This is improved
knowledge at higher cost, not a task-completion or overall query-efficiency win.
The successful task files remain byte-identical before and after model repair.

## What changed

R22 could execute parse-before-filter correctly while falsely predicting that
filter-before-parse would fail. R23 starts from the saved R22 A model and revisits
that known failure. The design is motivated by the earlier result; A is a
retrospective diagnostic, not an unseen benchmark. The private evaluator's
counterexample is never passed to the learner or challenge generator.

The controller derives adjacent swaps and single-action deletions from its
actually executed word, without operation meanings. The six-action successful
word yields 11 unique challenges: five swaps of length six and six deletions of
length five, totaling 60 input actions. The random control receives the same
11 lengths. Both execute every challenge, with fresh file-tool responses.

On A, the second swap changes the processing order. Kairo predicts
`report_mismatch`, but the real file tool returns `report_verified`. The challenge
therefore supplies a new observation that contradicts the model. This is an
actual query, not the evaluator silently repairing the learner.

The controller passes only the mismatching word to R18 FeedbackLearner, which
queries it again and screens prior experiment words using fresh labels. Repair
uses 690 acquisition queries and expands the learned model from eight to nine
states. Acceptance requires fresh feedback consistency and another validation
of the original successful word. A failed repair would discard the known-refuted
active model while preserving the already completed report; tests cover that
rejection path, which did not occur in the primary run.

The challenge grammar and repair controller are supplied by Codex. Kairo derives
the concrete experiment and revises its model from observations. It has not
invented the edit operators or an unrestricted representation language.

## Frozen comparisons

Each policy starts from the same saved R22 model and processes A, D, E, F in
fresh child processes, reloading its retained model from disk. A has the original
12 authored rows. D/E/F have 21/24/27 newly constructed rows, including zero
quantities and currency values with thousands separators. D retains the action
bindings; E/F use two frozen seeded permutations. Expected CSV totals were
constructed independently of the unchanged R22 backend parser before execution.
These are related presentations of one adapter, not four independent domains.

| Policy | A queries | D queries | E queries | F queries | Total queries | Query input actions | Exact final models | Correct reports |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Retention only | 1 | 1 | 1,640 | 1,209 | 2,851 | 25,308 | 2/4 | 4/4 |
| Random challenges | 12 | 12 | 1,651 | 1,220 | 2,895 | 25,548 | 2/4 | 4/4 |
| Plan challenges | 703 | 12 | 1,217 | 1,150 | 3,082 | 25,567 | 4/4 | 4/4 |

All policies take 24 actual task actions. Both challenge policies use exactly
44 challenge queries and 240 challenge input actions across the four tasks;
per-task length lists match. Random challenges do not refute any model in this
single seeded presentation. Plan challenges find one contradiction on A, repair
it, and retain the corrected model on D. Both controls preserve wrong A/D models.
All policies acquire exact E/F models after the binding changes.

The corrected history is associated with lower E/F acquisition costs: relative
to random challenges, plan challenges use 434 fewer queries on E and 70 fewer
on F. These savings offset part of A's 691-query extra cost, leaving **187 extra
queries overall**. This is the full retained-policy effect, not an isolated
causal estimate for a state count, seed type or single operator. There is no
demonstrated amortization of the entire repair cost in this sequence.

Common source history is the complete R22 cold A task: 1,027 queries, 9,231 query
input actions and six task actions, charged once per policy presentation.
Historical-plus-fresh queries are **3,878 / 3,922 / 4,109** for retention, random
and plan challenges; symbols are **34,539 / 34,779 / 34,798**. Historical and fresh
task actions total 30 per policy. The prior source cost is not zero or silently
repeated per task. It is a shared historical source.

## Actual files, model checks and limits

All 12 reports match frozen expected bytes. Probe operations and task execution
use separate created workspaces. A checkpoint of the actual rows, totals and
report files is taken immediately after task execution; every checkpoint matches
the final saved artifact bytes after challenges and repair. Post-success learning
does not undo or rewrite completed work.

Across primary runs: {c['queries']:,} queries, {c['input_symbols']:,} probe input actions,
and {c['task_actions']} actual task actions. Probe API operations: {c['probe_reads']:,} reads,
{c['probe_writes']:,} writes, {c['probe_unlinks']:,} unlinks and {c['probe_resets']:,} resets.
Execution: {c['execution_reads']} reads, {c['execution_writes']} writes, {c['execution_unlinks']} unlinks and
{c['execution_resets']} resets. Evaluator exploration, snapshot reads and artifact copying
are verification overhead, excluded from these backend API counters.

After each child exits, evaluator-only exploration enumerates the real reachable
file snapshots under the frozen cap of 64. Every fixed adapter has nine states.
Exhaustive product comparison establishes exactness for eight of the 12 final
models. It preserves the four wrong control models with explicit witnesses.
Neither private state tables nor their witnesses enter the learner. Code/input
separation is checked; it is not an OS security sandbox.

This is a single retrospective failure plus related new value/binding
presentations with fixed seeds. Nearby plan edits can miss other errors; random
controls may behave differently under other seeds. Four exact finite models do
not prove open-world robustness, general intelligence or autonomous invention.
The supplied tools and goal checker remain strong structure. No external model,
neural training, network service, package installation, spending or UI automation
was used. R22's costly archive-ranking change remains unpromoted and preserved.

## Verification and continuation

{receipt['tests_executed']} tests pass, including 11 new proposal, rejection and host-boundary
tests. A clean copy reproduces **{receipt['reproductions']['r23']['files']} files byte for byte**. All 12
controllers replay against fresh actual file operations; query labels, repair
provenance, meters and unchanged artifact checkpoints match. Source hashes stay
stable throughout reproduction. All **{receipt['prior_results_unchanged']:,} prior canonical outputs**,
tracked prior sources and 65 original R5 archive members remain unchanged.

Run `py -3.12 verify_r23.py`, then `py -3.12 review_r23.py`. Primary sources:
`R23_PROTOCOL.md`, `datasets/r23/FREEZE.json`, `kairo_r23/`, `results/r23/`,
`verification/R23_AUDIT.json` and `verification/R23_RECEIPT.json`.
Receipt SHA-256: `{sha(ROOT/'verification/R23_RECEIPT.json')}`.

These are same-author implementation and clean-reproduction checks. A separate
arithmetic/hash verifier, if recorded, covers only its named checks. Independent
scientific replication and unrestricted intelligence remain unproven.

Next work should test whether this method finds different, previously unseen
errors whose correction improves a later task, and whether experience can select
useful challenges at lower cost. Preserve the known-failure origin and all
control errors. Broader skill acquisition, representation integration, noisy
environments and autonomous primitive invention remain open requirements.
'''
    (ROOT/'R23_REPORT.md').write_text(report,encoding='utf-8')
    print(json.dumps({'passed':True,'report_sha256':sha(ROOT/'R23_REPORT.md'),'query_cost_vs_random':187}))


if __name__=='__main__':main()
