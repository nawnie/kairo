"""Prequential challenge evaluation: issue every forecast before its observation."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path

from kairo_r6a.programs import cost,experiment_pool
from kairo_r7.benchmark import check_frozen,records_from
from kairo_r7.freeze import write
from kairo_r7.learn import load
from kairo_r9.freeze import step as r9_step
from .freeze import origin,step
from .reference import fit as reference_fit,predict as reference_predict
from .researcher import ContinuingResearcher,challenge
from .temporal import TemporalSpace,canonical


def check_temporal(space,exp):
    from kairo_r6a.programs import Experiment
    records=[(Experiment.from_dict(r['experiment']),tuple(tuple(row) for row in r['observation'])) for r in space.records]
    models,counts=reference_fit(records)
    assert models==space.candidates() and counts==space.counters
    possibilities={reference_predict(m,t,exp,counts) for m in models for t in range(m['threshold_min'],m['threshold_max']+1)}
    assert possibilities==space.predictions(exp)


def run_case(public,truth,library,protocol,output,r9=False):
    records=records_from(public)
    execute=r9_step if r9 else step
    state=(0,0,0,0) if r9 else origin()
    for exp,obs in records:
        actual,state=execute(truth,exp.to_dict(),state)
        assert actual==obs
    learner=ContinuingResearcher(experiment_pool(),records,library)
    diagnostic_cost=0
    diagnostic_stop='diagnostic_budget'
    for _ in range(protocol['diagnostic_budget']):
        exp=learner.union.next_experiment()
        if exp is None:
            diagnostic_stop='representation_limit' if not learner.union.candidates else 'known_models_agree'
            break
        learner.predict(exp,'diagnostic')
        obs,state=execute(truth,exp.to_dict(),state)
        learner.observe(exp,obs)
        diagnostic_cost+=cost(exp)
    fixed=learner.union.candidates[:]
    baseline=[]
    probe_cost=0
    reference_points=[]
    resumed=None
    resumed_predictions_checked=0
    resume_predictions=[]
    continuation=[]
    temporal_at_challenge_start=len(learner.temporal.candidates()) if not learner.union.candidates else 0
    for index in range(protocol['challenge_trials']):
        exp=challenge(index)
        if index%16==0:
            check_temporal(learner.temporal,exp)
            reference_points.append(index)
        if resumed is not None:
            assert resumed.predictions(exp)==learner.temporal.predictions(exp)
            resumed_predictions_checked+=1
            resume_predictions.append(sorted(resumed.predictions(exp)))
        frozen_values=[]
        advanced=[]
        for program,current in fixed:
            value,after=program.run(exp,current)
            frozen_values.append(value)
            advanced.append((program,after))
        fixed=advanced
        unique=set(frozen_values)
        baseline_value=next(iter(unique)) if len(unique)==1 else None
        learner.predict(exp,'challenge')
        obs,state=execute(truth,exp.to_dict(),state)
        learner.observe(exp,obs)
        if resumed is not None:
            resumed.observe(exp,obs)
            continuation.append({'experiment':exp.to_dict(),'observation':obs})
        baseline.append({'challenge_index':index,'value':baseline_value,'observation':obs,
                         'status':'conditional_supported' if baseline_value is not None else 'unresolved',
                         'matched':None if baseline_value is None else baseline_value==obs})
        probe_cost+=cost(exp)
        if index==protocol['challenge_trials']//2-1:
            checkpoint=output/(public['dataset_id']+'_TEMPORAL.json')
            learner.temporal.save(checkpoint)
            resumed=TemporalSpace.load(checkpoint)
            assert resumed.export()==learner.temporal.export()
    check_temporal(learner.temporal,challenge(protocol['challenge_trials']))
    receipts=[r for r in learner.predictions if r['phase']=='challenge']
    counts=Counter((r['status'],r['matched']) for r in receipts)
    result={'dataset_id':public['dataset_id'],'group':truth.get('group','r9_delayed'),
            'diagnostic_stop':diagnostic_stop,'diagnostic_trials':sum(r['phase']=='diagnostic' for r in learner.predictions),
            'diagnostic_cost':diagnostic_cost,'challenge_trials':len(receipts),'challenge_cost':probe_cost,
            'fixed_models_at_start':len(fixed),'fixed_correct':sum(r['matched'] is True for r in baseline),
            'fixed_false_supported':sum(r['matched'] is False for r in baseline),
            'fixed_unresolved':sum(r['matched'] is None for r in baseline),
            'continued_conditional_correct':counts['conditional_supported',True],
            'continued_conditional_false':counts['conditional_supported',False],
            'continued_provisional_correct':counts['provisional_agreement',True],
            'continued_provisional_wrong':counts['provisional_agreement',False],
            'continued_unresolved':sum(r['status']=='unresolved' for r in receipts),
            'surprises':len(learner.revocations),'revocations':learner.revocations,
            'temporal_repairs_at_challenge_start':temporal_at_challenge_start,
            'final_temporal_candidates':learner.temporal.candidates(),
            'final_union_candidates':len(learner.union.candidates),
            'issued_predictions':learner.predictions,'fixed_baseline':baseline,
            'reference_checked_before_challenges':reference_points,'reference_final_checked':True,
            'resume_predictions_checked':resumed_predictions_checked,
            'resume_prediction_sha256':hashlib.sha256(canonical(resume_predictions)).hexdigest(),
            'final_temporal_state_sha256':learner.temporal.export()['sha256'],
            'scope':'temporal repair always provisional; finite challenge horizon does not exclude future change'}
    assert sum(result[k] for k in ('continued_conditional_correct','continued_conditional_false',
                                   'continued_provisional_correct','continued_provisional_wrong','continued_unresolved'))==len(receipts)
    write(output/(public['dataset_id']+'.json'),result)
    write(output/(public['dataset_id']+'_CONTINUATION.json'),continuation)
    print(public['dataset_id'],{k:result[k] for k in ('fixed_false_supported','continued_conditional_false','continued_provisional_wrong','continued_provisional_correct','continued_unresolved','surprises')},flush=True)
    return result


def run(data,r9_data,library_path,output):
    frozen=check_frozen(data)
    old_frozen=check_frozen(r9_data)
    library_hash=hashlib.sha256(library_path.read_bytes()).hexdigest()
    assert library_hash=='faa31d56edcdacbf857243ec927ee033673311bf827079d08d4273598378c49e'
    library=load(library_path)
    public=json.loads((data/'public.json').read_text())
    truths=json.loads((data/'private_truth.json').read_text())
    protocol=json.loads((data/'PROTOCOL.json').read_text())
    output.mkdir(parents=True,exist_ok=True)
    rows=[run_case(row,truths[row['dataset_id']],library,protocol,output) for row in public]
    old=next(r for r in json.loads((r9_data/'public.json').read_text()) if r['dataset_id']=='world_16')
    truth=json.loads((r9_data/'private_truth.json').read_text())['world_16']
    old={**old,'dataset_id':'r9_delayed_regression'}
    rows.append(run_case(old,truth,library,protocol,output,True))
    groups=defaultdict(list)
    for row in rows: groups[row['group']].append(row)
    fields=('challenge_trials','challenge_cost','fixed_correct','fixed_false_supported','fixed_unresolved',
            'continued_conditional_correct','continued_conditional_false','continued_provisional_correct',
            'continued_provisional_wrong','continued_unresolved','surprises','resume_predictions_checked')
    summary={'scope':'R10 continuing challenges and provisional temporal repair','goal_achieved':False,
             'worlds':len(rows),'groups':{g:{'worlds':len(rs),**{f:sum(r[f] for r in rs) for f in fields}} for g,rs in groups.items()},
             'library_sha256':library_hash,'repair_language':'supplied counters and single threshold; learned intervals have no fixed ceiling'}
    assert hashlib.sha256(library_path.read_bytes()).hexdigest()==library_hash
    summary['library_unchanged']=True
    write(output/'SUMMARY.json',summary)
    write(output/'FROZEN_INPUT_RECEIPT.json',{'r10':frozen,'r9':old_frozen})
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--data',type=Path,required=True)
    p.add_argument('--r9-data',type=Path,required=True)
    p.add_argument('--library',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    run(a.data,a.r9_data,a.library,a.output)
