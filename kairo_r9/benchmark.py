"""Family-blind input with evaluator-only mixed mechanisms and adverse controls."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path

from kairo_r6a.benchmark import question_sequences,serial
from kairo_r6a.programs import Experiment,cost,experiment_pool
from kairo_r7.benchmark import check_frozen,records_from
from kairo_r7.learn import load
from kairo_r7.programs import audit as boolean_audit
from kairo_r7.freeze import write
from .freeze import step
from .programs import FAMILIES,audit,language
from .reference import audit as reference_audit,answer as reference_answer
from .researcher import UnionResearcher


def questions_for(protocol):
    questions=tuple((e,) for e in experiment_pool())+question_sequences()
    return questions+tuple(tuple(Experiment(0,row['waits'],(row['action'],)*row['actions_per_trial'],1)
                                 for _ in range(row['trials'])) for row in protocol['long_questions'])


def run_case(records,truth,state,library,families,protocol):
    learner=UnionResearcher(experiment_pool(),records,library,families)
    initial=learner.family_counts()
    trace=[]
    stop='trial_budget'
    for _ in range(protocol['max_added_trials']):
        exp=learner.next_experiment()
        if exp is None:
            stop='representation_limit' if not learner.candidates else 'one_program' if len(learner.candidates)==1 else learner.last_selection['reason']
            break
        obs,state=step(truth,exp.to_dict(),state)
        selection=learner.last_selection
        learner.observe(exp,obs)
        trace.append({'experiment':exp.to_dict(),'observation':obs,'selection':selection,
                      'family_counts':learner.family_counts()})
    raw,stats=reference_audit(learner.records,families)
    assert [(key,s) for key,_,s in raw]==[(p.key,s) for p,s in learner.candidates]
    questions=questions_for(protocol)
    answers=learner.answers(questions)
    expected=[reference_answer(truth,state,q) for q in questions]
    checked=[]
    for sequence in questions:
        possible={reference_answer(spec,s,sequence) for _,spec,s in raw}
        checked.append({'status':'supported' if len(possible)==1 else 'unresolved',
                        'value':next(iter(possible)) if len(possible)==1 else None,
                        'alternatives':len(possible)})
    assert answers==checked
    return {'initial_family_counts':initial,'trace':trace,'stop':stop,
            'added_trials':len(trace),'intervention_cost':sum(cost(Experiment.from_dict(t['experiment'])) for t in trace),
            'explanation':learner.explanation(),'answers':answers,'expected_answers':expected,
            'supported_correct':sum(a['status']=='supported' and a['value']==e for a,e in zip(answers,expected)),
            'false_supported':sum(a['status']=='supported' and a['value']!=e for a,e in zip(answers,expected)),
            'unresolved':sum(a['status']=='unresolved' for a in answers),'questions_total':len(questions),
            'initial_programs_audited':learner.initial_audit['programs_tested'],
            'consistency_action_predictions':learner.total_consistency_action_predictions,
            'selection_action_predictions':learner.prediction_action_checks,
            'reference_action_predictions_final_audit':stats['action_predictions'],
            'exact_reference_survivors_and_answers':True}


def compatibility(r8_data):
    hashes=check_frozen(r8_data)
    rows=json.loads((r8_data/'public.json').read_text())
    result=[]
    for row in rows:
        records=records_from(row)
        union,stats=audit(records)
        expected,_=boolean_audit(records)
        actual=[(p.model.update,p.model.output,s) for p,s in union if p.family=='boolean']
        assert actual==[(p.update,p.output,s) for p,s in expected]
        result.append({'dataset_id':row['dataset_id'],'boolean_survivors':len(expected),
                       'union_family_counts':dict(Counter(p.family for p,_ in union)),
                       'exact_boolean_candidate_preservation':True})
    return {'r8_input_hashes':hashes,'worlds':len(result),'rows':result}


def run(data,library_path,output,r8_data):
    hashes=check_frozen(data)
    library_hash=hashlib.sha256(library_path.read_bytes()).hexdigest()
    assert library_hash=='faa31d56edcdacbf857243ec927ee033673311bf827079d08d4273598378c49e'
    library=load(library_path)
    public=json.loads((data/'public.json').read_text())
    truths=json.loads((data/'private_truth.json').read_text())
    protocol=json.loads((data/'PROTOCOL.json').read_text())
    rows=[]
    for row in public:
        records=records_from(row)
        truth=truths[row['dataset_id']]
        state=(0,0,0,0)
        for exp,observed in records:
            actual,state=step(truth,exp.to_dict(),state)
            assert actual==observed
        policies={}
        for name in protocol['policies']:
            families=FAMILIES if name=='union' else (name,)
            policies[name]=run_case(records,truth,state,library,families,protocol)
            r=policies[name]
            print(row['dataset_id'],name,r['supported_correct'],r['false_supported'],r['unresolved'],r['explanation']['family_counts'],flush=True)
        result={'dataset_id':row['dataset_id'],'group':truth['group'],'policies':policies}
        write(output/(row['dataset_id']+'.json'),serial(result))
        rows.append(result)
    groups=defaultdict(list)
    for r in rows: groups[r['group']].append(r)
    summary={'scope':'R9 complete union of existing finite representation families','goal_achieved':False,
             'worlds':len(rows),'programs_by_family':dict(Counter(p.family for p in language())),
             'groups':{},'library_sha256':library_hash}
    for group,members in groups.items():
        entry={'worlds':len(members),'policies':{}}
        for policy in protocol['policies']:
            entry['policies'][policy]={field:sum(r['policies'][policy][field] for r in members) for field in
                                       ('added_trials','intervention_cost','supported_correct','false_supported','unresolved','questions_total',
                                        'consistency_action_predictions','selection_action_predictions')}
        summary['groups'][group]=entry
    assert hashlib.sha256(library_path.read_bytes()).hexdigest()==library_hash
    summary['library_unchanged']=True
    write(output/'SUMMARY.json',summary)
    write(output/'FROZEN_INPUT_RECEIPT.json',hashes)
    write(output/'R8_COMPATIBILITY.json',compatibility(r8_data))
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--library',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--r8-data',type=Path,required=True)
    args=parser.parse_args()
    run(args.data,args.library,args.output,args.r8_data)
