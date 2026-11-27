"""Evaluate composed causes and the cost of trusting the simplest live story."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from kairo_r6a.benchmark import question_sequences, serial, write_json
from kairo_r6a.programs import Experiment, experiment_pool
from .language import Circuit
from .reference import execute, survivors
from .researcher import CompositionalResearcher
from .growing import GrowingResearcher


def fixtures():
    parity = ((0, 1, 1, 0), (0, 1, 1, 0))
    truths = (
        Circuit(*parity, sensor_mask=(0, 0, 1)),
        Circuit((0, 1), context_mask=(1, 1), sensor_mask=(0, 0, 1)),
        Circuit(*parity, context_mask=(0, 1)),
        Circuit(*parity, context_mask=(0, 1), sensor_mask=(0, 0, 1)),
        Circuit(*parity, sensor_mask=(0, 0, 1), reset_mode='double_required'),
        Circuit(*parity, context_mask=(1, 0), reset_mode='alternate_drop'),
    )
    # Every composed cause gives exactly this same small starting stream.
    initial = [
        {'experiment': Experiment(2, 0, (0,)).to_dict(), 'observation': [[0]]},
        {'experiment': Experiment(0, 0, (1,)).to_dict(), 'observation': [[1]]},
    ]
    public = [{'dataset_id': f'composed_{i + 1:02d}', 'initial_evidence': initial} for i in range(len(truths))]
    private = {row['dataset_id']: truth.ast() for row, truth in zip(public, truths)}
    return public, private


def truth_answers(ast, state, questions):
    answers = []
    for sequence in questions:
        runtime, trace = state, []
        for exp in sequence:
            obs, runtime = execute(ast, exp.to_dict(), runtime)
            trace.append(obs)
        answers.append(serial(trace))
    return answers


def run_case(public, truth_ast, policy='audit', max_complexity=3, max_trials=20):
    pool = experiment_pool()
    learner = (GrowingResearcher(pool, max_complexity) if policy == 'growing' else
               CompositionalResearcher(pool, max_complexity, policy))
    state, records, trace = (0, 0, 0, 0), [], []
    for row in public['initial_evidence']:
        obs, state = execute(truth_ast, row['experiment'], state)
        if serial(obs) != row['observation']:
            raise AssertionError('public/private disagreement')
        learner.observe(Experiment.from_dict(row['experiment']), obs)
        records.append(row)
    initial = {'minimum_complexity': learner.minimum_complexity(),
               'candidate_count': len(learner.candidates),
               'complexity_counts': dict(Counter(p.complexity for p, _ in learner.candidates))}
    stop = 'trial_budget'
    for _ in range(max_trials):
        exp = learner.next_experiment()
        if exp is None:
            stop = ('representation_limit' if not learner.candidates else
                    'selected_models_agree' if learner.last_selection is None else
                    learner.last_selection['reason'])
            break
        selected = learner.last_selection
        simple_predictions = {p.run(exp, s)[0] for p, s in learner.minimum_candidates()}
        before = learner.minimum_complexity()
        obs, state = execute(truth_ast, exp.to_dict(), state)
        learner.observe(exp, obs)
        row = {'experiment': exp.to_dict(), 'observation': serial(obs)}
        records.append(row)
        trace.append({**row, 'selection': selected,
                      'refuted_unanimous_simple_prediction': len(simple_predictions) == 1 and obs not in simple_predictions,
                      'simple_prediction': serial(next(iter(simple_predictions))) if len(simple_predictions) == 1 else None,
                      'minimum_before': before, 'minimum_after': learner.minimum_complexity(),
                      'remaining': len(learner.candidates)})
    # Exhaustive one-step pool plus six fixed multi-step/control questions.
    questions = tuple((e,) for e in pool) + question_sequences()
    answers = serial(learner.answers(questions))
    provisional = serial(learner.provisional_answers(questions))
    expected = truth_answers(truth_ast, state, questions)
    supported_correct = sum(a['status'] == 'supported' and a['value'] == y for a, y in zip(answers, expected))
    wrong_supported = sum(a['status'] == 'supported' and a['value'] != y for a, y in zip(answers, expected))
    wrong_provisional = sum(a['status'] == 'provisional' and a['value'] != y for a, y in zip(provisional, expected))
    reference = survivors(records, learner.max_complexity)
    reference_counts = dict(Counter(d for d, _, _ in reference))
    actual_counts = dict(Counter(p.complexity for p, _ in learner.candidates))
    checks = []
    for sequence, answer in zip(questions, answers):
        possibilities = set()
        for _, ast, rs in reference:
            rt, predicted = rs, []
            for exp in sequence:
                obs, rt = execute(ast, exp.to_dict(), rt)
                predicted.append(obs)
            possibilities.add(tuple(predicted))
        expected_answer = {'status': 'supported' if len(possibilities) == 1 else 'unresolved',
                           'value': serial(next(iter(possibilities))) if len(possibilities) == 1 else None,
                           'alternatives': len(possibilities)}
        if policy == 'growing' and learner.max_complexity < learner.maximum_bound:
            if expected_answer['status'] == 'supported':
                expected_answer['status'] = 'provisional'
            expected_answer['reason'] = 'larger_composition_bounds_not_yet_audited'
        checks.append(expected_answer == answer)
    if reference_counts != actual_counts or not all(checks):
        raise AssertionError('separate reference verifier disagrees')
    return {'dataset_id': public['dataset_id'], 'policy': policy, 'max_complexity': max_complexity,
            'initial': initial, 'generated_counts': learner.generated_counts,
            'minimum_growth': learner.growth_events,
            'compile_events': getattr(learner, 'compile_events', []),
            'added_trials': len(trace), 'stop_reason': stop, 'trace': trace,
            'representation_audits': sum(r['selection'].get('representation_audit', False) for r in trace),
            'refuted_simple_predictions': sum(r['refuted_unanimous_simple_prediction'] for r in trace),
            'explanation': learner.explanation(),
            'surviving_executable_asts': [p.ast() for p, _ in learner.candidates],
            'questions_total': len(questions),
            'supported_correct': supported_correct, 'false_supported': wrong_supported,
            'unresolved': sum(a['status'] == 'unresolved' for a in answers),
            'false_provisional_if_trusted': wrong_provisional,
            'answers': answers, 'provisional_answers': provisional, 'expected_answers': expected,
            'reference_check': {'passed': True, 'complexity_counts': reference_counts,
                                'questions_checked': len(checks)}}


def run(output):
    public, private = fixtures()
    write_json(output / 'datasets/public.json', public)
    write_json(output / 'datasets/private_truth_asts.json', private)
    summary = {'scope': 'supplied compositional DSL, edit bound 3; exact synthetic observations',
               'configurations': {}}
    for policy in ('minimal_only', 'audit', 'growing'):
        rows = []
        for row in public:
            result = run_case(row, private[row['dataset_id']], policy)
            write_json(output / f"{row['dataset_id']}_{policy}.json", result)
            rows.append(result)
            print(f"{policy} {row['dataset_id']}: {result['supported_correct']}/{result['questions_total']} audited, "
                  f"{result['false_provisional_if_trusted']} false provisional, {result['added_trials']} trials", flush=True)
        summary['configurations'][policy] = {
            'datasets': len(rows), 'questions_total': sum(r['questions_total'] for r in rows),
            'supported_correct': sum(r['supported_correct'] for r in rows),
            'false_supported': sum(r['false_supported'] for r in rows),
            'unresolved': sum(r['unresolved'] for r in rows),
            'false_provisional_if_trusted': sum(r['false_provisional_if_trusted'] for r in rows),
            'added_trials': sum(r['added_trials'] for r in rows),
            'representation_audits': sum(r['representation_audits'] for r in rows),
            'refuted_simple_predictions': sum(r['refuted_simple_predictions'] for r in rows),
            'reference_checks_passed': all(r['reference_check']['passed'] for r in rows),
            'per_dataset': [{k: r[k] for k in ('dataset_id', 'initial', 'explanation', 'added_trials',
                                              'representation_audits', 'refuted_simple_predictions')}
                            for r in rows],
        }
    # Preserve actual failures: a hard cost-2 cap can falsely support a cheaper
    # story. This is measured as a limitation, never asserted to be a passing guard.
    limited = [run_case(row, private[row['dataset_id']], 'audit', 2) for row in public[3:]]
    write_json(output / 'DEPTH_LIMIT.json', limited)
    summary['depth_limit'] = [{k: r[k] for k in ('dataset_id', 'explanation', 'false_supported', 'unresolved')}
                              for r in limited]
    write_json(output / 'SUMMARY.json', summary)
    refresh_manifest(output)
    print(json.dumps({k: {a: b for a, b in v.items() if a != 'per_dataset'}
                      for k, v in summary['configurations'].items()}, indent=2))
    return summary


def refresh_manifest(output):
    """Hash only the files owned by this benchmark, excluding retained pilots."""
    public, _ = fixtures()
    paths = ['datasets/public.json', 'datasets/private_truth_asts.json', 'DEPTH_LIMIT.json', 'SUMMARY.json']
    paths += [f"{row['dataset_id']}_{policy}.json" for row in public
              for policy in ('minimal_only', 'audit', 'growing')]
    hashes = {relative: hashlib.sha256((output / relative).read_bytes()).hexdigest()
              for relative in sorted(paths)}
    write_json(output / 'SHA256.json', hashes)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--output', type=Path, required=True)
    run(ap.parse_args().output)
