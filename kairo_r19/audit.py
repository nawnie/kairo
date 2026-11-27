"""Replay observed work and evaluate restricted profiles without trusting summaries."""
import argparse
from collections import defaultdict
import io
import json
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r11.model import Model
from kairo_r11.reference import execute,equivalence
from kairo_r12.benchmark import sha
from kairo_r15.benchmark import oracle
from kairo_r15.client import digest
from kairo_r15.planner import advance,plan
from kairo_r18.benchmark import FeedbackHost
from .client import run as replay_macro,raw
from .extract import extract
from .benchmark import Host


def audit(root):
    data=root/'datasets/r19'; load=lambda p:json.loads(p.read_text())
    protocol=load(data/'PROTOCOL.json'); goal=load(data/'GOAL.json'); macro=load(data/'MACRO.json')
    assert extract(load(data/'DONORS.json'))==macro
    frozen=load(data/'FREEZE.json')
    assert all(sha(root/name)==value for name,value in frozen['source_files'].items())
    for donor in load(data/'DONORS.json'):
        original=load(root/donor['source']); ep=next(e for e in original['episodes'] if e['task']==donor['task'])
        assert donor['plans']==[p['actions'] for p in ep['plans']] and donor['actions']==ep['actions']
    initial=load(data/'INITIAL_LEARNING.json'); totals=defaultdict(int); cases=[]
    for world in load(data/'private_worlds.json'):
        target=world['model']; base=root/'results/r19'/world['id']; rows=load(base/'SUMMARY.json')['policies']
        optimum=oracle(target,goal); case={'case':world['id'],'optimal_actions':optimum,'policies':[]}
        for policy in ('adaptive_macro','sweep_macro'):
            path=base/policy; boot=load(path/'BOOTSTRAP.json'); result=load(path/'RESULT.json'); events=load(path/'EVENTS.json')
            assert boot=={'alphabet':target['alphabet'],'goal':goal,'protocol':protocol,'policy':policy,
                'macro':{k:macro[k] for k in ('schema','macro','representation_grammar_supplied','global_world_model')}}
            tape=iter(events); host=Host(target,protocol)
            def call(req):
                event=next(tape); assert event['request']==req
                response=host.handle(req); assert response==event['response']; return response
            assert replay_macro(boot,call)==result and next(tape,None) is None
            # Independent direct table replay additionally checks actual action goals.
            state=target['initial']; progress=0; violation=False
            for action in result['actions']:
                state,output=target['transitions'][state][action['action']]
                progress,violated=advance(goal,progress,output); violation |= violated
                assert action=={'action':action['action'],'output':output,'progress':progress}
            assert (result['status']=='success')==(progress==len(goal['require']))
            assert (result['status']=='violation')==violation
            profile={str(k):list(execute(target,raw(macro['macro'],k)))[-len(macro['macro']['suffix']):]==macro['macro']['suffix_outputs'] for k in range(33)}
            hypothesis=result['hypothesis']; errors=[]
            if hypothesis['status']=='conditional_monotonic':
                errors=[int(k) for k,v in profile.items() if v != (hypothesis['threshold'] is None or int(k)<hypothesis['threshold'])]
            assert load(path/'EVALUATION.json')=={'feasible':optimum is not None,'optimal_actions':optimum,
                'raw_profile':profile,'conditional_profile_errors':errors,'global_model_claim':False}
            assert all(profile[k]==v for k,v in result['samples'].items())
            if policy=='sweep_macro':assert result['samples']==profile
            summary=next(r for r in rows if r['policy']==policy)
            assert summary['fresh_queries']==host.queries and summary['fresh_input_symbols']==host.symbols
            assert summary['execution_actions']==host.steps and summary['task_resets']==host.resets
            assert summary['status']==result['status'] and summary['wrong_conditional_profile']==bool(errors)
            boundary=load(path/'BOUNDARY.json')
            assert not boundary['private_files_copied']
            assert set(boundary['copied_files'])=={'kairo_r15/__init__.py','kairo_r15/planner.py','kairo_r19/__init__.py','kairo_r19/client.py'}
            case['policies'].append({'policy':policy,'status':result['status'],'profile_errors':errors})
            totals['macro_queries']+=host.queries; totals['macro_symbols']+=host.symbols
            totals['execution_actions']+=host.steps; totals['task_resets']+=host.resets
            totals['tasks']+=1; totals['wrong_conditional_profiles']+=bool(errors)
            totals['refuted_interventions']+=summary['intervention_refuted']
        path=base/'model_feedback'; result=load(path/'RESULT.json'); events=load(path/'EVENTS.json')
        original_summary=load(path/'SUMMARY.json'); episode=result['episodes'][0]; epochs=result['epochs']
        tasks=[{'id':'task_01','phase':0,'goal':goal}]; querygroups=defaultdict(list)
        for line in (path/'QUERY_LOG.jsonl').read_text().splitlines():
            row=json.loads(line); assert row['output']==list(execute(target,row['word']))
            querygroups[row['acquisition']].append(row)
        host=FeedbackHost([world],tasks,protocol,'feedback',io.StringIO())
        for event in events:
            req=event['request']; assert host.handle(req)==event['response']
            if req['op']=='begin_acquisition':
                for row in querygroups[host.acquisition]:
                    response=host.handle({'op':'learn_query','task':'task_01','word':row['word']})
                    assert response=={'output':row['output']}
        assert not host.active and host.events==events and host.acquisitions==load(path/'ACQUISITIONS.json')
        assert host.queries==original_summary['queries'] and host.symbols==original_summary['input_symbols']
        seensteps=[e for e in events if e['request']['op']=='step']; assert len(seensteps)==len(episode['actions'])
        for event,action in zip(seensteps,episode['actions']):
            assert event['request']['action']==action['action'] and event['response']['output']==action['output']
        models={digest(initial):Model.from_dict(initial['model'])}; exact=[]
        for epoch in epochs:
            learning=epoch['learning']; rowsq=querygroups[epoch['acquisition']]
            assert digest(learning)==epoch['learning_sha256']
            assert [len(rowsq),sum(len(r['word']) for r in rowsq)]==[learning['queries'],learning['input_symbols']]
            if learning['model']:
                model=Model.from_dict(learning['model']);models[epoch['learning_sha256']]=model
                eq=equivalence(target,learning['model']);exact.append(eq['equivalent'])
                # A bounded acquisition may be globally wrong. Never discard it.
                totals['nonexact_reference_acquisitions']+=not eq['equivalent']
            else:totals['rejected_reference_acquisitions']+=1
            feedback=learning['task_feedback']
            assert feedback['old_response_labels_loaded']==0
            for word in feedback['priority_words']:
                fresh=[r for r in rowsq if r['word'][:len(word)]==word]
                assert fresh
                source=epoch['feedback_source']
                # The primary trigger must come from actual failed task execution.
                actual_word=[e['request']['action'] for e in seensteps]
                assert word==actual_word or any(p['word']==word for rec in episode['recognitions'] for p in rec['probes'])
            for check in feedback['checks']:
                assert check['observed']==list(execute(target,check['word'])) and check['freshly_observed']
        # Independently restore each reference plan at its remaining action budget.
        pi=0; used=0; ready=False
        for event in events:
            op=event['request']['op']
            if op in ('start_task','restart'):ready=False
            if op in ('step','end_task') and not ready:
                stored=episode['plans'][pi]; pi+=1; ready=True
                assert stored['actions']==plan(models[stored['learning_sha256']],goal,40-used)
                totals['reference_plans']+=1
            if op=='step':used+=1
        assert pi==len(episode['plans']) and used==len(episode['actions'])
        evaluation=load(path/'EVALUATION.json')
        assert [e['exact_equivalence']['equivalent'] for e in evaluation['epochs'] if e['exact_equivalence'] is not None]==exact
        assert evaluation['tasks'][0]['optimal_actions']==optimum
        summary=next(r for r in rows if r['policy']=='model_feedback')
        assert summary['fresh_queries']==host.queries+host.challenge_queries+sum(host.rq.values())
        assert summary['fresh_input_symbols']==host.symbols+host.challenge_symbols+sum(host.rs.values())
        assert summary['status']==episode['status'] and summary['execution_actions']==used
        boundary=load(path/'BOUNDARY.json'); assert not boundary['private_files_copied']
        assert not any(any(s in name for s in ('environment','benchmark','private','datasets')) for name in boundary['copied_files'])
        totals['reference_queries']+=summary['fresh_queries'];totals['reference_symbols']+=summary['fresh_input_symbols']
        totals['execution_actions']+=used;totals['tasks']+=1
        totals['task_resets']+=summary['task_resets'];totals['execution_restarts']+=summary['execution_restarts']
        case['policies'].append({'policy':'model_feedback','status':episode['status'],'acquired_exact':exact})
        cases.append(case)
    return {'passed':True,'goal_achieved':False,'counts':dict(totals),'cases':cases,
        'scope':'Deterministic local replay and private finite-table evaluation; not independent scientific replication.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    receipt=audit(Path.cwd());write(args.output,receipt);print(json.dumps(receipt['counts']))
