"""Frozen evaluation of actual prior-guided interventions and search work."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from kairo_r6a.benchmark import question_sequences,serial
from kairo_r6a.programs import cost,experiment_pool
from kairo_r7.benchmark import check_frozen,records_from
from kairo_r7.freeze import step,write
from kairo_r7.learn import load
from kairo_r7.reference import audit as reference_audit,answers as reference_answers
from .researcher import PriorResearcher
from .search import search


def encode_search(result):
    result = dict(result)
    p = result['candidate']
    result['candidate'] = {'update':p.update,'output':p.output} if p else None
    return result


def active_case(records,truth,state,library,policy,max_trials):
    pool = experiment_pool()
    questions = tuple((e,) for e in pool)+question_sequences()
    learner = PriorResearcher(pool,records,library,policy)
    trace = []
    initial_count = len(learner.candidates)
    for _ in range(max_trials):
        exp = learner.next_experiment()
        if exp is None:
            break
        obs,state = step(truth,exp.to_dict(),state)
        selection = learner.last_selection
        learner.observe(exp,obs)
        trace.append({'experiment':exp.to_dict(),'observation':obs,
                      'selection':selection,'remaining':len(learner.candidates)})
    raw,reference_stats = reference_audit(learner.records)
    assert raw == [(p.update,p.output,s) for p,s in learner.candidates]
    expected = reference_answers(truth,state,questions)
    actual = learner.answers(questions)
    ref = []
    for sequence in questions:
        values = {reference_answers({'update':u,'output':o},s,(sequence,))[0] for u,o,s in raw}
        ref.append({'status':'supported' if len(values)==1 else 'unresolved',
                    'value':next(iter(values)) if len(values)==1 else None,'alternatives':len(values)})
    assert actual == ref
    return {'initial_candidates':initial_count,'final_candidates':len(raw),'trace':trace,
            'added_trials':len(trace),
            'intervention_cost':sum(cost(next(e for e in pool if e.to_dict()==t['experiment'])) for t in trace),
            'prediction_action_checks':learner.prediction_action_checks,
            'constraint_action_checks':learner.total_action_checks,
            'reference_action_checks_final_solve':reference_stats['action_checks'],
            'supported_correct':sum(a['status']=='supported' and a['value']==e for a,e in zip(actual,expected)),
            'false_supported':sum(a['status']=='supported' and a['value']!=e for a,e in zip(actual,expected)),
            'unresolved':sum(a['status']=='unresolved' for a in actual),
            'questions_total':len(questions),'answers':actual,'expected_answers':expected,
            'reference_exact_survivors_and_answers':True,'last_selection':learner.last_selection}


def run(data,library_path,output):
    hashes = check_frozen(data)
    library_hash = hashlib.sha256(library_path.read_bytes()).hexdigest()
    assert library_hash == 'faa31d56edcdacbf857243ec927ee033673311bf827079d08d4273598378c49e'
    library = load(library_path)
    public = json.loads((data/'public.json').read_text())
    truths = json.loads((data/'private_truth.json').read_text())
    protocol = json.loads((data/'PROTOCOL.json').read_text())
    rows = []
    questions = tuple((e,) for e in experiment_pool())+question_sequences()
    for row in public:
        records = records_from(row)
        truth = truths[row['dataset_id']]
        state = (0,0,0,0)
        for exp,obs in records:
            actual,state = step(truth,exp.to_dict(),state)
            assert actual == obs
        searches = {}
        expected = reference_answers(truth,state,questions)
        for mode in ('general','learned','portfolio'):
            result = search(records,library,mode)
            limited = search(records,library,mode,protocol['search_action_budget'])
            assert (limited['candidate'] is not None) == (result['action_checks']<=protocol['search_action_budget'])
            proposed = result['candidate']
            predictions = reference_answers({'update':proposed.update,'output':proposed.output},result['state'],questions)
            searches[mode] = {'full':encode_search(result),'limited':encode_search(limited),
                              'provisional_correct_queries':sum(a==e for a,e in zip(predictions,expected)),
                              'questions_total':len(questions)}
        bound = 2*min(searches[m]['full']['action_checks'] for m in ('general','learned'))
        assert searches['portfolio']['full']['action_checks'] <= bound
        policies = {policy:active_case(records,truth,state,library,policy,protocol['max_added_trials'])
                    for policy in protocol['policies']}
        result = {'dataset_id':row['dataset_id'],'group':truth['group'],'search':searches,
                  'search_two_arm_work_bound':bound,'policies':policies}
        write(output/(row['dataset_id']+'.json'),serial(result))
        rows.append(result)
        print(row['dataset_id'], {p:(r['added_trials'],r['intervention_cost']) for p,r in policies.items()},flush=True)
    groups = defaultdict(list)
    for row in rows:
        groups[row['group']].append(row)
    summary = {'scope':'R8 finite-language learned priors in search and intervention choice',
               'goal_achieved':False,'worlds':len(rows),'groups':{},'library_sha256':library_hash,
               'all_portfolio_two_arm_work_bounds_pass':True,'search_action_budget':protocol['search_action_budget']}
    for group,members in groups.items():
        entry = {'worlds':len(members),'search':{},'policies':{}}
        for mode in ('general','learned','portfolio'):
            entry['search'][mode] = {
                'full_action_checks':sum(r['search'][mode]['full']['action_checks'] for r in members),
                'budget_successes':sum(r['search'][mode]['limited']['candidate'] is not None for r in members),
                'provisional_correct_queries':sum(r['search'][mode]['provisional_correct_queries'] for r in members)}
        for policy in protocol['policies']:
            item = {field:sum(r['policies'][policy][field] for r in members) for field in
                    ('added_trials','intervention_cost','prediction_action_checks','constraint_action_checks',
                     'supported_correct','false_supported','unresolved','questions_total')}
            item['cost_wins_vs_uniform'] = sum(r['policies'][policy]['intervention_cost']<r['policies']['uniform']['intervention_cost'] for r in members)
            item['cost_losses_vs_uniform'] = sum(r['policies'][policy]['intervention_cost']>r['policies']['uniform']['intervention_cost'] for r in members)
            item['different_action_traces_vs_uniform'] = sum([t['experiment'] for t in r['policies'][policy]['trace']] !=
                                                            [t['experiment'] for t in r['policies']['uniform']['trace']] for r in members)
            entry['policies'][policy] = item
        summary['groups'][group] = entry
    assert hashlib.sha256(library_path.read_bytes()).hexdigest() == library_hash
    summary['library_unchanged'] = True
    write(output/'SUMMARY.json',summary)
    write(output/'FROZEN_INPUT_RECEIPT.json',hashes)
    print(json.dumps(summary,indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--library',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    run(args.data,args.library,args.output)
