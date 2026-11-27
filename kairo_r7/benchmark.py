"""Frozen transfer evaluator; reports prior benefits AND costs, not emergence."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from kairo_r6a.benchmark import question_sequences, serial
from kairo_r6a.programs import Experiment, experiment_pool, replay
from kairo_r6b.language import compile_language
from .freeze import step, write
from .learn import load
from .programs import propose, ordered_programs
from .reference import audit as reference_audit, answers as reference_answers
from .researcher import ConstraintResearcher


def records_from(row):
    return [(Experiment.from_dict(r['experiment']), tuple(tuple(x) for x in r['observation']))
            for r in row['initial_evidence']]


def check_frozen(root):
    freeze = json.loads((root / 'FREEZE.json').read_text())
    actual = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in freeze['files']}
    if actual != freeze['files']:
        raise AssertionError('frozen dataset changed')
    return actual


def proposal_result(records, library, truth, truth_state, questions, budget):
    result = propose(records, library, 4096)
    candidate = result['candidate']
    # Full rank is measured too; the frozen budget remains 128 regardless of
    # the observed ranks. No threshold was tuned after seeing transfer outcomes.
    rank = result['programs_tested']
    expected = reference_answers(truth, truth_state, questions)
    correct = False
    if candidate is not None:
        actual = []
        for sequence in questions:
            state, trace = result['state'], []
            for exp in sequence:
                obs, state = candidate.run(exp, state)
                trace.append(obs)
            actual.append(tuple(trace))
        correct = actual == expected
    return {'full_search_rank': rank, 'within_frozen_budget': candidate is not None and rank <= budget,
            'within_budget_programs_tested': min(rank, budget),
            'correct_on_all_initial_state_questions': correct,
            'status': 'provisional' if candidate is not None and rank <= budget else 'search_budget_exhausted',
            'candidate': {'update': candidate.update, 'output': candidate.output} if candidate else None,
            'macro_use': result['macro_use']}


def run_case(public, truth, library, budget, max_trials):
    records = records_from(public)
    truth_state = (0, 0, 0, 0)
    for exp, observed in records:
        obs, truth_state = step(truth, exp.to_dict(), truth_state)
        if obs != observed:
            raise AssertionError('public/private evidence mismatch')
    pool = experiment_pool()
    questions = tuple((e,) for e in pool) + question_sequences()
    proposal = {name: proposal_result(records, lib, truth, truth_state, questions, budget)
                for name, lib in (('empty_library', None), ('learned_library', library))}
    learner = ConstraintResearcher(pool, records)
    initial_constraint_checks = learner.total_action_checks
    initial_candidates = len(learner.candidates)
    trace = []
    stop = 'trial_budget'
    for _ in range(max_trials):
        exp = learner.next_experiment()
        if exp is None:
            stop = ('representation_limit' if not learner.candidates else
                    'one_program' if len(learner.candidates) == 1 else learner.last_selection['reason'])
            break
        selected = learner.last_selection
        obs, truth_state = step(truth, exp.to_dict(), truth_state)
        learner.observe(exp, obs)
        trace.append({'experiment': exp.to_dict(), 'observation': serial(obs), 'selection': selected,
                      'remaining': len(learner.candidates), 'constraint_stats': learner.last_constraint_stats})
    answer = serial(learner.answers(questions))
    expected = serial(reference_answers(truth, truth_state, questions))
    raw, stats = reference_audit(learner.records)
    actual = [(p.update, p.output, s) for p, s in learner.candidates]
    if raw != actual:
        raise AssertionError('constraint survivor set differs from exhaustive verifier')
    correct = sum(a['status'] == 'supported' and a['value'] == e for a, e in zip(answer, expected))
    false = sum(a['status'] == 'supported' and a['value'] != e for a, e in zip(answer, expected))
    ref_answers = []
    for sequence in questions:
        possibilities = set()
        for update, output, state in raw:
            value = reference_answers({'update': update, 'output': output}, state, (sequence,))[0]
            possibilities.add(value)
        ref_answers.append({'status': 'supported' if len(possibilities) == 1 else 'unresolved',
                            'value': serial(next(iter(possibilities))) if len(possibilities) == 1 else None,
                            'alternatives': len(possibilities)})
    if ref_answers != answer:
        raise AssertionError('reference answers differ')
    return {'dataset_id': public['dataset_id'], 'group': truth['group'],
            'proposal_search': proposal, 'initial_candidates': initial_candidates,
            'initial_constraint_action_checks': initial_constraint_checks,
            'added_trials': len(trace), 'trace': trace, 'stop_reason': stop,
            'explanation': learner.explanation(), 'supported_correct': correct,
            'false_supported': false, 'questions_total': len(questions),
            'unresolved': sum(a['status'] == 'unresolved' for a in answer),
            'answers': answer, 'expected_answers': expected,
            'constraint_checks_final_solve': learner.last_constraint_stats['action_checks'],
            'exhaustive_reference_checks_final_solve': stats['action_checks'],
            'reference_verification': {'exact_survivor_set': True, 'exact_answers': True,
                                       'raw_programs_tested': stats['semantic_programs_tested']}}


def run(data, library_path, output):
    frozen = check_frozen(data)
    before = hashlib.sha256(library_path.read_bytes()).hexdigest()
    library = load(library_path)  # Stored artifact is loaded before transfer input.
    if library['source_training_sha256'] != frozen['training_public.json']:
        raise AssertionError('library training provenance mismatch')
    public = json.loads((data / 'transfer_public.json').read_text())
    truths = json.loads((data / 'private_truth.json').read_text())
    protocol = json.loads((data / 'PROTOCOL.json').read_text())
    rows = []
    for row in public:
        result = run_case(row, truths[row['dataset_id']], library,
                          protocol['proposal_budget'], protocol['max_added_trials'])
        write(output / (row['dataset_id'] + '.json'), result)
        rows.append(result)
        print(f"{result['dataset_id']}: {result['supported_correct']}/{result['questions_total']}; "
              f"proposal ranks {result['proposal_search']['empty_library']['full_search_rank']} -> "
              f"{result['proposal_search']['learned_library']['full_search_rank']}", flush=True)
    groups = defaultdict(list)
    for row in rows:
        groups[row['group']].append(row)
    summary = {'scope': 'R7 learned update abstraction; true intelligence remains unproven',
               'frozen_proposal_budget': protocol['proposal_budget'], 'groups': {}}
    for group, members in groups.items():
        summary['groups'][group] = {
            'worlds': len(members), 'supported_correct': sum(r['supported_correct'] for r in members),
            'questions_total': sum(r['questions_total'] for r in members),
            'false_supported': sum(r['false_supported'] for r in members),
            'unresolved': sum(r['unresolved'] for r in members),
            'added_trials': sum(r['added_trials'] for r in members),
            'empty_library_budget_success': sum(r['proposal_search']['empty_library']['within_frozen_budget'] for r in members),
            'learned_library_budget_success': sum(r['proposal_search']['learned_library']['within_frozen_budget'] for r in members),
            'empty_library_total_full_ranks': sum(r['proposal_search']['empty_library']['full_search_rank'] for r in members),
            'learned_library_total_full_ranks': sum(r['proposal_search']['learned_library']['full_search_rank'] for r in members),
            'constraint_action_checks_final_solves': sum(r['constraint_checks_final_solve'] for r in members),
            'exhaustive_action_checks_final_solves': sum(r['exhaustive_reference_checks_final_solve'] for r in members),
        }
    training = json.loads((data / 'training_public.json').read_text())
    old_language = []
    for row in training:
        records = records_from(row)
        count = sum(replay(p, records) is not None for p in compile_language(3))
        old_language.append({'dataset_id': row['dataset_id'], 'r6b_consistent_circuits': count,
                             'r6b_circuits_tested': 11664})
    write(output / 'R6B_REPRESENTATION_FAILURE.json', old_language)
    after = hashlib.sha256(library_path.read_bytes()).hexdigest()
    if before != after:
        raise AssertionError('test episodes modified learned library')
    summary['library_unchanged_during_transfer'] = True
    summary['library_file_sha256'] = after
    summary['learned_macros'] = len(library['macros'])
    summary['r6b_representation_check'] = old_language
    summary['accounting'] = {
        'proposal_ranks': 'separate measured search-order experiment; first candidate is provisional',
        'certification': 'complete constraint-derived candidate set checked against separate exhaustive reference',
        'comparison_unit': 'one action/observation consistency check; not a wall-clock speed claim',
        'attribution': 'constraint pruning benefits are algorithmic; not credited to the learned macro',
        'preprocessing': '256-function Boolean catalog and macro instantiation costs are not in rank metric',
    }
    write(output / 'SUMMARY.json', summary)
    write(output / 'FROZEN_INPUT_RECEIPT.json', frozen)
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--library', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.data, args.library, args.output)
