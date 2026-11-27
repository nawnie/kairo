"""Evaluator owns synthetic private truth; the learner receives observations only."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .programs import Experiment, experiment_pool
from .reference import step, survivors
from .researcher import Researcher


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, sort_keys=True) + '\n').encode('utf-8'))


def fixtures():
    initial = (Experiment(1, 0, (0,)), Experiment(0, 0, (1,)), Experiment(0, 1, (1,)))
    public, private = [], {}
    for polarity in (0, 1):
        parity = tuple(y ^ polarity for y in (0, 1, 1, 0))
        truths = (
            {'family': 'history', 'outputs': parity, 'transitions': (0, 1, 1, 0)},
            {'family': 'context', 'outputs': parity},
            {'family': 'sensor', 'outputs': (polarity, 1 ^ polarity), 'mask': (0, 0, 1)},
            {'family': 'reset', 'outputs': parity, 'transitions': (0, 1, 1, 0),
             'reset_mode': 'double_required'},
        )
        for truth in truths:
            did = f'dataset_{len(public) + 1:02d}'
            public.append({'dataset_id': did, 'initial_evidence': [
                {'experiment': exp.to_dict(), 'observation': [[y ^ polarity]]}
                for exp, y in zip(initial, (0, 1, 0))]})
            private[did] = truth
    return public, private


def question_sequences():
    # Fixed independently of candidate disagreement or hidden truth. Every query
    # starts from a copy of the final runtime, not a magical global reset.
    return (
        (Experiment(0, 0, (0, 1, 1)),),
        (Experiment(1, 0, (1, 0)),),
        (Experiment(2, 0, (1, 0)),),
        (Experiment(0, 1, (0, 1)),),
        (Experiment(0, 0, (1,), 2),),
        (Experiment(0, 0, (0,)), Experiment(1, 1, (1,), 2)),
    )


def serial(value):
    return json.loads(json.dumps(value))


def expected_answers(truth, state, questions):
    answers = []
    for sequence in questions:
        qs = state
        trace = []
        for exp in sequence:
            obs, qs = step(truth, exp.to_dict(), qs)
            trace.append(obs)
        answers.append(serial(trace))
    return answers


def run_case(public, truth, families, pool=None, questions=None, max_trials=12):
    pool = experiment_pool() if pool is None else pool
    questions = question_sequences() if questions is None else questions
    learner = Researcher(pool, families)
    state = (0, 0, 0, 0)
    records, probes = [], []
    for row in public['initial_evidence']:
        exp = Experiment.from_dict(row['experiment'])
        obs, state = step(truth, row['experiment'], state)
        if serial(obs) != row['observation']:
            raise AssertionError('frozen public evidence does not reproduce')
        learner.observe(exp, obs)
        records.append(row)
    initial_counts = learner.family_counts()
    stop = 'trial_budget'
    for _ in range(max_trials):
        exp = learner.next_experiment()
        if exp is None:
            stop = ('representation_limit' if not learner.candidates else
                    'one_program' if len(learner.candidates) == 1 else
                    learner.last_selection['reason'])
            break
        selection = learner.last_selection
        obs, state = step(truth, exp.to_dict(), state)
        learner.observe(exp, obs)
        row = {'experiment': exp.to_dict(), 'observation': serial(obs)}
        records.append(row)
        probes.append({**row, 'selection': selection, 'survivors': learner.family_counts()})
    answers = serial(learner.answers(questions))
    expected = expected_answers(truth, state, questions)
    correct = sum(a['status'] == 'supported' and a['value'] == e for a, e in zip(answers, expected))
    wrong = sum(a['status'] == 'supported' and a['value'] != e for a, e in zip(answers, expected))
    # Separate generator + interpreter checks the full survivor set and predictions.
    reference = survivors(records, families)
    reference_counts = dict(sorted(Counter(p['family'] for p, _ in reference).items()))
    reference_predictions = []
    for sequence in questions:
        poss = set()
        for spec, rs in reference:
            trace = []
            for exp in sequence:
                obs, rs = step(spec, exp.to_dict(), rs)
                trace.append(obs)
            poss.add(tuple(trace))
        reference_predictions.append({'status': 'supported' if len(poss) == 1 else 'unresolved',
                                      'value': serial(next(iter(poss))) if len(poss) == 1 else None,
                                      'alternatives': len(poss)})
    check = reference_counts == learner.family_counts() and reference_predictions == answers
    if not check:
        raise AssertionError('reference evaluator disagrees with learner')
    return {
        'dataset_id': public['dataset_id'], 'initial_family_counts': initial_counts,
        'growth_events': learner.growth_events, 'added_trials': len(probes),
        'stop_reason': stop, 'explanation': learner.explanation(), 'trace': probes,
        'questions': [[e.to_dict() for e in q] for q in questions],
        'answers': answers, 'expected_answers': expected,
        'supported_correct': correct, 'false_supported': wrong,
        'unresolved': sum(a['status'] == 'unresolved' for a in answers),
        'reference_check': {'passed': check, 'survivors_by_family': reference_counts},
    }


def negative_controls():
    # History clock and sensor clock are exactly equivalent when every experiment
    # consists of one action/read with no reset or wait. Preserve the ambiguity.
    restricted = (Experiment(0, 0, (0,)), Experiment(0, 0, (1,)))
    clock_truth = {'family': 'sensor', 'outputs': (0, 1), 'mask': (0, 1)}
    records, state = [], (0, 0, 0, 0)
    for _ in range(4):
        exp = restricted[0]
        obs, state = step(clock_truth, exp.to_dict(), state)
        records.append({'experiment': exp.to_dict(), 'observation': serial(obs)})
    ambiguous = run_case({'dataset_id': 'restricted_interventions', 'initial_evidence': records},
                         clock_truth, ('history', 'context', 'sensor', 'reset'),
                         restricted, [(e,) for e in restricted])
    # A period-five sensor is deliberately outside every supplied repair grammar.
    outside = {'family': 'sensor', 'outputs': (0, 1), 'mask': (0, 0, 0, 0, 1)}
    records, state = [], (0, 0, 0, 0)
    for _ in range(6):
        exp = Experiment(0, 0, (0,), 2)
        obs, state = step(outside, exp.to_dict(), state)
        records.append({'experiment': exp.to_dict(), 'observation': serial(obs)})
    limit = run_case({'dataset_id': 'period_five_outside_language', 'initial_evidence': records},
                     outside, ('history', 'context', 'sensor', 'reset'))
    return {'restricted_interventions': ambiguous, 'outside_grammar': limit}


def run(output):
    public, private = fixtures()
    write_json(output / 'datasets/public.json', public)
    write_json(output / 'datasets/private_truth.json', private)
    summary = {'scope': 'R6a finite supplied repair grammars; no autonomous grammar invention',
               'configurations': {}}
    for name, families in (
        ('history_only', ('history',)),
        ('competing_repairs', ('history', 'context', 'sensor', 'reset')),
    ):
        rows = [run_case(p, private[p['dataset_id']], families) for p in public]
        for row in rows:
            write_json(output / f"{row['dataset_id']}_{name}.json", row)
        summary['configurations'][name] = {
            'datasets': len(rows), 'questions': 6 * len(rows),
            'supported_correct': sum(r['supported_correct'] for r in rows),
            'false_supported': sum(r['false_supported'] for r in rows),
            'unresolved': sum(r['unresolved'] for r in rows),
            'added_trials': sum(r['added_trials'] for r in rows),
            'datasets_all_questions_correct': sum(r['supported_correct'] == 6 for r in rows),
            'reference_checks_passed': all(r['reference_check']['passed'] for r in rows),
            'per_dataset': [{k: r[k] for k in ('dataset_id', 'initial_family_counts',
                                              'added_trials', 'explanation', 'stop_reason')}
                            for r in rows],
        }
    controls = negative_controls()
    write_json(output / 'NEGATIVE_CONTROLS.json', controls)
    summary['controls'] = {k: {'explanation': r['explanation'], 'stop_reason': r['stop_reason'],
                               'supported_correct': r['supported_correct'],
                               'false_supported': r['false_supported'], 'unresolved': r['unresolved'],
                               'reference_check': r['reference_check']['passed']}
                           for k, r in controls.items()}
    write_json(output / 'SUMMARY.json', summary)
    hashes = {str(p.relative_to(output)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(output.rglob('*.json')) if p.name != 'SHA256.json'}
    write_json(output / 'SHA256.json', hashes)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = run(args.output)
    print(json.dumps({k: {a: b for a, b in v.items() if a != 'per_dataset'}
                      for k, v in result['configurations'].items()}, indent=2))
    print(json.dumps(result['controls'], indent=2))
