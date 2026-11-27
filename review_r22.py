"""Report only receipt-backed R22 results and explicitly preserve regressions."""
import json
from pathlib import Path
from kairo_r11.model import Model
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha

ROOT=Path(__file__).resolve().parent
load=lambda name:json.loads((ROOT/name).read_text())


def main():
    receipt=load('verification/R22_RECEIPT.json');audit=load('verification/R22_AUDIT.json')
    assert receipt['passed'] and not receipt['goal_achieved'] and receipt['fresh_process_audit']==audit
    assert all(sha(ROOT/name)==value for name,value in receipt['source_sha256'].items())
    assert audit['counts']['file_task_actions']==audit['counts']['file_execution_actions']==54
    files=load('results/r22/files/SUMMARY.json')['policies'];assert [p['queries'] for p in files]==[3074,2182,2183]
    assert all(p['successes']==3 and p['execution_actions']==18 for p in files)
    lane={}
    for version in (21,22):
        for policy in ('validated_memory','unchecked_memory'):
            base=ROOT/f'results/r{version}';base=base/'memory' if version==22 else base
            rows=[json.loads(p.read_text()) for p in base.glob(f'window_*/{policy}/SUMMARY.json')]
            assert len(rows)==3
            lane[f'r{version}_{policy}']={k:sum(r[k] for r in rows) for k in ('successes','queries','input_symbols','execution_actions')}
    assert lane['r22_validated_memory']==dict(successes=27,queries=67,input_symbols=1326,execution_actions=617)
    assert lane['r22_unchecked_memory']==dict(successes=23,queries=34,input_symbols=592,execution_actions=534)
    wrong=[]
    for p in (ROOT/'results/r22/files').glob('*/*/EVALUATION.json'):
        evaluation=json.loads(p.read_text());assert evaluation['complete'] and evaluation['states']==9
        if not evaluation['equivalence']['equivalent']:
            result=json.loads((p.parent/'RESULT.json').read_text());word=evaluation['equivalence']['counterexample']
            predicted=Model.from_dict(result['retained']['model']).run(word);actual=execute(evaluation['model'],word)
            assert predicted!=actual
            wrong.append({'task':p.parent.relative_to(ROOT/'results/r22/files').as_posix(),'word':word,
                'predicted':predicted,'actual':actual})
    assert len(wrong)==6
    review={'passed':True,'goal_achieved':False,'memory_totals':lane,'file_policies':files,'wrong_file_models':wrong,
        'negative_ranking_is_not_promoted':True,'meter_correction':'Audit initially added host steps and backend actions to the same key. Separate keys now agree at 54; original task outputs unchanged.',
        'verification_receipt_sha256':sha(ROOT/'verification/R22_RECEIPT.json')}
    (ROOT/'verification/R22_REVIEW.json').write_text(json.dumps(review,indent=2)+'\n')
    report=f'''# Kairo R22: learn and reuse a real file workflow

Verified local checkpoint, 2026-09-08. The full intelligence objective remains
active and unproven. Physical source:
`D:\\Codex-Projects\\Desktop\\Active Projects\\Research\\Kairo`.

Kairo discovers a six-action CSV processing workflow through observed tool
responses, saves correct regional revenue reports, reuses the workflow on a
second dataset, and learns a replacement after the action bindings change.
All **nine actual reports** match independently frozen expected bytes and totals.
The learner receives six action names and a goal, with no pipeline recipe,
operation bindings, source rows, expected totals or backend implementation.

This expands the generic symbolic learner/planner beyond the earlier delivery
simulation into real local file operations. The datasets, tools, grammar and
goal checker are supplied. This is useful bounded workflow learning, not proof
of general intelligence, autonomous tool invention or unrestricted computer use.

## The concrete result

Dataset A contains 12 authored orders; B has 15; C has 18. The six private
operations load rows, parse quantity/currency, filter completed orders, aggregate
regional revenue, save a CSV, and verify its bytes. Numbers and filtering may
occur in either order. Re-ingesting raw rows invalidates derived outputs.
Each query actually resets three owned probe files and performs the requested
file operations. Actual task execution uses a separate workspace.

The discovered A/B execution is:

`op_3 → op_1 → op_5 → op_4 → op_0 → op_2`

The corresponding observed responses are rows loaded, numbers ready, rows
filtered, totals ready, report saved and report verified. Kairo inferred the
sequence from observations; Codex supplied the available tool implementations.
C changes the action bindings. The old plan fails validation, triggers fresh
acquisition, and the replacement also finishes in six actual actions.

The saved C report is directly inspectable at
`results/r22/files/evidence_first/C/ARTIFACTS/report.csv`:

| Region | Revenue |
|---|---:|
| East | 306.38 |
| North | 509.47 |
| South | 396.44 |
| West | 488.14 |

These are authored fixture values, not actual business revenue. Frozen answers
were calculated from numeric generator inputs before the backend was written;
the backend separately parses the CSV prices and quantities. Primary fixtures
do not establish coverage of arbitrary CSV formats, malformed data or prices
with thousands separators. Tests cover rejected invalid numbers and tampered
reports separately.

## Transfer costs and controls

Each policy starts with no CSV experience, processes A, B, C in fresh child
processes, and restores retained artifacts from disk. Cold acquisition ignores
the prior model. All successful proposed plans receive a current validation.
Decision-query caching is confined to the current task; acquisition requests
fresh labels. Historical delivery models/macros are not used in this lane.

| Policy | A queries | B queries | C queries | Total queries | Input actions in queries | Actual task actions | Reports correct |
|---|---:|---:|---:|---:|---:|---:|---:|
| Learn each time | 1,027 | 1,027 | 1,020 | 3,074 | 27,027 | 18 | 3/3 |
| Retain model | 1,027 | 1 | 1,154 | 2,182 | 19,014 | 18 | 3/3 |
| Evidence first | 1,027 | 1 | 1,155 | 2,183 | 19,021 | 18 | 3/3 |

Model retention saves 892 queries, **29.02% including first acquisition**, over
this three-task sequence. Evidence-first reuse saves 891, **28.99%**. Its ledger
does not beat ordinary model retention: it adds one query and seven input
actions. Both save acquisition on B, but transferred seeds/validation cost more
than cold acquisition on the changed C binding. Preserve that negative transfer:
retained C adds 134 queries and evidence-first C adds 135 versus cold C.

All policies together perform 7,439 queries, 65,062 probe input actions and
54 actual task actions. Probe operations: 64,999 reads, 25,762 writes,
12,587 unlinks and 7,439 resets. Actual execution: 72 reads, 45 writes,
zero unlinks and nine resets. Evaluator exploration and artifact-copy operations
are excluded from these backend API meters. They are verification work, not
learner queries. Exact owned-root checks constrain the three removable files.

## Successful work still leaves wrong knowledge

After each child exits, the evaluator explores real reachable file snapshots.
All nine fixed adapters have nine reachable byte states within the frozen cap
of 64. Exhaustive product comparison finds **six wrong retained models**:
A and B for all three policies. Their models have eight states and miss the
alternative successful order, filter before number parsing. They predict
report mismatch for `op_3, op_5, op_1, op_4, op_0, op_2`, while actual files
produce report verified. The primary learner never receives this evaluator
witness. All three C models match their fixed nine-state adapter exactly.

The important unresolved defect is incomplete knowledge after task success.
Having a working plan does not establish that another plan cannot work.
The next experiment should test a bounded, generic way to challenge alternative
workflows using observations, without injecting this private witness or simply
raising a depth after seeing the answer. Exact fixed-adapter agreement is still
not general operating-system competence.

## Negative evidence: a preserved regression

A separate lane repeats the same three R21 nine-task schedules. The only policy
change ranks archived proposals by current exact-word evidence: supported first,
unobserved second, refuted last, then original length/lexicographic ordering.
Refuted words remain available for later checks after possible change. All
validation requirements and task budgets are unchanged. Prior R21 outputs are
frozen comparison sources; the stateless control is not newly rerun here.

| Memory policy | Version | Completed | Queries | Query input actions | Actual task actions |
|---|---|---:|---:|---:|---:|
| Validated | R21 | 27/27 | 67 | 1,151 | 442 |
| Validated | R22 | 27/27 | 67 | 1,326 | 617 |
| Unchecked | R21 | 23/27 | 34 | 592 | 443 |
| Unchecked | R22 | 23/27 | 34 | 592 | 534 |

**Do not promote this ranking as an improvement.** It favors longer supported
words, adding 175 actual actions for validated memory and 91 for unchecked
memory, with no completion or query improvement. The unchecked policy still
fails task 4 on all three schedules and task 5 on window 13. Exact negative
evidence can demote a known failed word without proving an unknown longer word
will work. Profile consistency does not make unchecked execution reliable.
The full task-level cost regressions and failures are retained in
`verification/R22_AUDIT.json`. R21 remains the cheaper validated reference.

The memory lane shares R21's historical acquisition costs, 207,388 queries and
2,784,527 input actions once per full three-schedule presentation. These are
separate from the CSV lane, whose reported totals already include its own first
acquisition. No cross-domain transfer of delivery knowledge is claimed.

## Verification and boundaries

- {receipt['tests_executed']} tests pass, including 14 new ranking/file tests.
- {receipt['reproductions']['r22']['files']} output files reproduce byte for byte in a clean copy.
- All 54 memory decisions and nine file tasks replay against fresh backend
  responses; file read/write/reset meters and saved artifact bytes match.
- {receipt['prior_results_unchanged']} earlier canonical outputs, prior tracked source hashes and
  all 65 original R5 archive members remain unchanged.
- Child input/code separation is checked. It is not an OS security sandbox.
- No external inference, pretrained model, neural training, GPU, network device,
  package installation or browser validation was used for these results.

An initial audit summary counted execution actions twice (108). The original
task records consistently reported 54. The corrected audit separates host task
actions from backend actions and requires equality; its earlier receipt remains
at `verification/R22_AUDIT_BEFORE_METER_FIX.json`. No experimental results or
frozen budgets changed. The first clean receipt used that earlier audit and is
preserved as `verification/R22_RECEIPT_BEFORE_METER_FIX.json`; the corrected clean
run supersedes it and checks that source hashes stay unchanged throughout.
Clean verification uses a 600-second harness timeout for
actual disk queries; experimental query/action limits remain frozen.

Run `py -3.12 verify_r22.py`, then `py -3.12 review_r22.py` for reproduction and
report checks. Primary sources: `R22_PROTOCOL.md`, `datasets/r22/FREEZE.json`,
`kairo_r22/`, `results/r22/`, `verification/R22_RECEIPT.json` and
`verification/R22_AUDIT.json`. Verification receipt SHA-256:
`{sha(ROOT/'verification/R22_RECEIPT.json')}`.

These checks are same-author implementation/reproduction checks. A separate
arithmetic/hash verifier, if recorded, has only its explicitly bounded scope;
there is no independent scientific replication or proof of true intelligence.
Next work should preserve this practical lane, improve exploration after success
and avoid the measured action-cost regression in negative-evidence ranking.
'''
    (ROOT/'R22_REPORT.md').write_text(report,encoding='utf-8')
    print(json.dumps({'review_passed':True,'wrong_models_preserved':len(wrong),'report_sha256':sha(ROOT/'R22_REPORT.md')}))


if __name__=='__main__':main()
