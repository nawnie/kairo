"""Re-execute decisions against recorded queries and replay private table outputs."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r11.model import Model
from kairo_r11.reference import execute,equivalence
from kairo_r12.benchmark import sha
from kairo_r15.benchmark import oracle
from kairo_r15.planner import advance,plan
from kairo_r19.client import raw,satisfies
from .client import run
from .benchmark import Host


class NullLog:
    def write(self,_):pass


def audit(root):
    data=root/'datasets/r20';load=lambda path:json.loads(path.read_text())
    freeze=load(data/'FREEZE.json');assert all(sha(root/name)==value for name,value in freeze['sources'].items())
    protocol=load(data/'PROTOCOL.json');initial=load(data/'INITIAL_LEARNING.json');macro=load(data/'MACRO.json')
    counts=defaultdict(int);cases=[]
    for case in load(data/'private_cases.json'):
        target=case['model'];goal=case['goal'];optimum=oracle(target,goal);policies=[]
        base=root/'results/r20'/case['id'];outer=load(base/'SUMMARY.json')
        for policy in protocol['policies']:
            path=base/policy;boot=load(path/'BOOTSTRAP.json');expected=load(path/'RESULT.json')
            assert set(boot)==({'alphabet','goal','protocol','retained','policy','macro'} if policy=='hybrid' else {'alphabet','goal','protocol','retained','policy'})
            assert boot['goal']==goal and boot['retained']==initial and boot['protocol']==protocol
            assert boot['alphabet']==target['alphabet'] and boot['policy']==policy
            if policy=='hybrid':assert boot['macro']=={k:macro[k] for k in ('schema','macro','representation_grammar_supplied','global_world_model')}
            events=load(path/'EVENTS.json');tape=iter(events);host=Host(target,protocol,policy,NullLog())
            feedback_labels={};learning=expected['learning']
            with (path/'LEARN_QUERIES.jsonl').open() as stream:
                query_tape=iter(stream)
                def replay(request):
                    response=host.handle(request)
                    if request['op']=='learn_query':
                        saved=json.loads(next(query_tape));assert saved=={'word':request['word'],'outputs':response['outputs']}
                        for word in learning['task_feedback']['priority_words']:
                            if request['word'][:len(word)]==word:feedback_labels[tuple(word)]=response['outputs'][:len(word)]
                    else:
                        saved=next(tape);assert saved=={'request':request,'response':response}
                    return response
                actual=run(boot,replay)
                assert next(tape,None) is None and next(query_tape,None) is None
            assert json.loads(json.dumps(actual))==expected
            assert host.events==events
            state=target['initial'];progress=0;violation=False
            for row in expected['actions']:
                state,output=target['transitions'][state][row['action']]
                progress,violated=advance(goal,progress,output);violation |= violated
                assert row=={'action':row['action'],'output':output,'progress':progress}
            assert (expected['status']=='success')==(progress==len(goal['require']))
            assert (expected['status']=='violation')==violation
            for validation in expected['validations']:
                observed=list(execute(target,validation['word']))
                assert validation['outputs']==observed and validation['accepted']==satisfies(goal,observed)
                if validation['edit']:
                    edit=validation['edit'];i=edit['position'];word=validation['word']
                    assert word[:i]+word[i+1:]==edit['parent_word'] and word[i]==edit['action']
            artifact=expected['repair_artifact']
            if artifact:
                assert artifact['word']==[a['action'] for a in expected['actions']]
                assert artifact['observed_execution']==list(execute(target,artifact['word']))
                assert satisfies(goal,artifact['observed_execution']);counts['restored_repair_artifacts']+=1
            assert expected['proposals'][0]['word']==plan(Model.from_dict(initial['model']),goal,40)
            exact=equivalence(target,learning['model']) if learning and learning['model'] else None
            if learning:
                assert learning['queries']==host.aq and learning['input_symbols']==host.asym
                assert learning['task_feedback']['old_response_labels_loaded']==0
                assert learning['task_feedback']['priority_words']==[expected['initial_failure']['word']]
                for check in learning['task_feedback']['checks']:
                    assert check['freshly_observed']==(tuple(check['word']) in feedback_labels)
                    if check['freshly_observed']:assert check['observed']==feedback_labels[tuple(check['word'])]
                counts['acquisitions']+=1
            errors=[];record=expected['macro']
            if record:
                assert record['actual_task_steps']==0 and record['adapter_actions_replayed_from_queries']
                m=macro['macro'];hypothesis=record['hypothesis']
                truth={str(k):list(execute(target,raw(m,k)))[-len(m['suffix']):]==m['suffix_outputs'] for k in range(33)}
                assert all(truth[k]==v for k,v in record['samples'].items())
                if hypothesis['status']=='conditional_monotonic':
                    errors=[int(k) for k,value in truth.items() if value != (hypothesis['threshold'] is None or int(k)<hypothesis['threshold'])]
                counts['macro_runs']+=1
            evaluation={'optimal_actions':optimum,'feasible_within_budget':optimum is not None and optimum<=40,
                'acquired_model_equivalence':exact,'macro_conditional_profile_errors':errors}
            assert json.loads(json.dumps(evaluation))==load(path/'EVALUATION.json')
            summary=load(path/'SUMMARY.json');assert summary==next(p for p in outer['policies'] if p['policy']==policy)
            assert summary['fresh_queries']==host.queries+host.aq and summary['fresh_input_symbols']==host.symbols+host.asym
            assert summary['execution_actions']==host.steps and summary['status']==expected['status']
            assert summary['feasible']==evaluation['feasible_within_budget']
            boundary=load(path/'BOUNDARY.json');assert not boundary['private_files_copied'] and boundary['child_exitcode']==0
            assert not any(any(k in name for k in ('environment','benchmark','private','datasets')) for name in boundary['copied_files'])
            assert all((root/name).is_file() for name in boundary['copied_files'])
            for key,value in {'tasks':1,'local_queries':host.queries,'local_symbols':host.symbols,
                'acquisition_queries':host.aq,'acquisition_symbols':host.asym,'execution_actions':host.steps,
                'task_resets':host.resets,'profile_errors':bool(errors),'nonexact_acquired_models':exact is not None and not exact['equivalent'],
                'rejected_acquired_models':learning is not None and learning['model'] is None}.items():counts[key]+=value
            policies.append({'policy':policy,'status':expected['status'],'selected_source':expected['selected_source'],
                'macro_profile_errors':errors,'acquired_exact':exact['equivalent'] if exact else None})
        cases.append({'case':case['id'],'optimal_actions':optimum,'policies':policies})
    return {'passed':True,'goal_achieved':False,'counts':dict(counts),'cases':cases,
        'scope':'Fresh decision replay, observation/table audit and finite equivalence; owner-run, not independent scientific replication.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result=audit(Path.cwd());write(args.output,result);print(json.dumps(result['counts']))
