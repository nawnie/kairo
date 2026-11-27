"""Fresh-process audit of observations, recognition decisions and retained plans."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r11.model import Model
from kairo_r11.reference import execute,equivalence
from kairo_r15.benchmark import oracle
from kairo_r15.client import digest
from kairo_r15.planner import plan
from kairo_r16.history import History
from kairo_r17.recognize import recognize


def audit(root,case_id):
    data=root/'datasets/r18';out=root/'results/r18'/case_id
    case=next(c for c in json.loads((data/'CASES.json').read_text()) if c['id']==case_id)
    tasks=case['tasks'];by_id={t['id']:t for t in tasks}
    worlds=json.loads((data/'private_worlds.json').read_text());protocol=json.loads((data/'PROTOCOL.json').read_text())
    initial=json.loads((data/'INITIAL_LEARNING.json').read_text());totals=defaultdict(int)
    assert equivalence(worlds[0]['model'],initial['model'])['equivalent']
    for policy in protocol['policies']:
        base=out/policy;result=json.loads((base/'RESULT.json').read_text());summary=json.loads((base/'SUMMARY.json').read_text())
        events=json.loads((base/'EVENTS.json').read_text());epochs=result['epochs'];evaluations=json.loads((base/'EVALUATION.json').read_text())
        history=History(protocol['history_limit']);retained=initial if policy!='cold' else None;history.add(retained)
        models={digest(initial):Model.from_dict(initial['model'])};meters=defaultdict(lambda:[0,0]);restored={}
        feedback_cache={};first_seen={};epoch_evaluations=[]
        for epoch in epochs:
            assert digest(epoch['learning'])==epoch['learning_sha256']
            restored[epoch['acquisition']]=Model.from_dict(epoch['learning']['model']);models[epoch['learning_sha256']]=restored[epoch['acquisition']]
            epoch_evaluations.append({'acquisition':epoch['acquisition'],'task':epoch['task'],
                'exact_equivalence':equivalence(worlds[by_id[epoch['task']]['phase']]['model'],epoch['learning']['model'])})
        with (base/'QUERY_LOG.jsonl').open() as stream:
            for line in stream:
                row=json.loads(line);epoch=epochs[row['acquisition']-1];assert epoch['task']==row['task']
                target=worlds[by_id[row['task']]['phase']]['model']
                assert list(execute(target,row['word']))==row['output']
                assert restored[row['acquisition']].run(row['word'])==tuple(row['output'])
                meters[row['acquisition']][0]+=1;meters[row['acquisition']][1]+=len(row['word'])
                for word in epoch['learning'].get('task_feedback',{}).get('priority_words',[]):
                    if row['word'][:len(word)]==word:
                        key=(row['acquisition'],tuple(word));feedback_cache[key]=row['output'][:len(word)]
                        first_seen.setdefault(key,meters[row['acquisition']][0])
        for epoch in epochs:assert meters[epoch['acquisition']]==[epoch['learning']['queries'],epoch['learning']['input_symbols']]
        assert sum(v[0] for v in meters.values())==summary['queries']
        assert sum(v[1] for v in meters.values())==summary['input_symbols']
        task_index=epoch_index=0;pending=None;needs_reset=False;recognition_active=False;recognition_evaluations=[]
        counts=defaultdict(int)
        for event in events:
            req=event['request'];res=event['response'];op=req['op']
            if op=='start_task':
                task=tasks[task_index];episode=result['episodes'][task_index];task_index+=1
                assert req['task']==task['id']==episode['task']
                target=worlds[task['phase']]['model'];goal=task['goal'];state=target['initial']
                action_index=progress=plan_index=challenge_index=batch_index=recognition_index=switch_index=0
                pred_state=0;plan_position=0;plan_ready=False;expected_plan=None
                violation=False;task_acquisitions=0;proposals=None;proposal_index=0
                attempt_actions=[];attempt_outputs=[];trigger_reason=trigger_word=trigger_observed=None
            else:assert req['task']==task['id']
            if op in ('step','challenge_query','end_task') and not plan_ready:
                model=models[digest(retained)];expected_plan=plan(model,goal,40-action_index)
                stored=episode['plans'][plan_index];plan_index+=1
                assert stored=={'learning_sha256':digest(retained),'actions':expected_plan}
                plan_ready=True;pred_state=0;plan_position=0;counts['plans']+=1
            if op=='begin_recognition':
                assert policy in ('discriminate','guarded','feedback') and not recognition_active and recognition_index==0
                assert trigger_reason is not None
                source=episode['recognitions'][recognition_index];recognition_index+=1
                tape=iter(source['probes'])
                def replay_query(kind,word):
                    row=next(tape);assert row['kind']==kind and row['word']==word
                    observed=list(execute(target,word));assert observed==row['observed'];return observed
                chosen,record=recognize(history.artifacts,goal,40-action_index,trigger_word,trigger_observed,
                    replay_query,protocol,policy in ('guarded','feedback'))
                assert next(tape,None) is None
                record.update(task=task['id'],prior_hash=digest(retained),reason=trigger_reason,remaining_actions=40-action_index)
                assert record==source
                recognition_active=True;probe_index=0;counts['recognitions']+=1
                matches={digest(a):equivalence(target,a['model'])['equivalent'] for a in history.artifacts}
                selected=record['selected_hash']
                recognition_evaluations.append({'task':task['id'],'status':record['status'],
                    'pool_exact_matches':matches,'world_matches_any_archived_model':any(matches.values()),
                    'selected_hash':selected,'selected_exact':matches[selected] if selected else None})
                counts['novel_world_recognitions']+=int(not any(matches.values()))
                counts['wrong_provisional_switches']+=int(selected is not None and not matches[selected])
            elif op=='recognition_query':
                assert recognition_active
                row=record['probes'][probe_index];probe_index+=1
                assert req['kind']==row['kind'] and req['word']==row['word'] and res=={'output':row['observed']}
                counts[row['kind']+'_queries']+=1;counts[row['kind']+'_symbols']+=len(row['word']);needs_reset=True
            elif op=='end_recognition':
                assert recognition_active and probe_index==len(record['probes'])
                assert req['selected_hash']==record['selected_hash'] and req['status']==record['status']
                recognition_active=False;needs_reset=True
                if chosen is not None:
                    assert episode['switches'][switch_index]=={'from_hash':digest(retained),'to_hash':digest(chosen),
                        'recognition_index':recognition_index,'task':task['id']}
                    switch_index+=1;retained=chosen;plan_ready=False;proposals=None;proposal_index=0;counts['switches']+=1
            elif op=='begin_acquisition':
                assert not recognition_active and pending is None and task_acquisitions<1
                pending=epochs[epoch_index];epoch_index+=1;task_acquisitions+=1
                assert pending['task']==task['id'] and pending['acquisition']==res['acquisition']
                assert pending['parent_sha256']==(digest(retained) if policy!='cold' else None)
                if policy=='cold':assert pending['reason']=={'type':'cold'} and action_index==0
                else:
                    assert pending['reason']==trigger_reason
                    candidate=models[pending['learning_sha256']]
                    counts['known_task_contradictions_after_acquisition']+=int(candidate.run(trigger_word)!=tuple(trigger_observed))
                    if policy=='feedback':
                        failures=[p for r in episode['recognitions'] for p in r['probes'] if p['kind']=='guard' and any(v!=p['observed'] for v in p['predictions'].values())]
                        assert pending['feedback_source']=={'trigger_word':trigger_word,'trigger_observed':trigger_observed,'recognition_failures':failures}
            elif op=='end_acquisition':
                assert pending and (req['queries'],req['symbols'])==(pending['learning']['queries'],pending['learning']['input_symbols'])
                retained=pending['learning'];history.add(retained);pending=None;needs_reset=True;plan_ready=False
            elif op=='challenge_query':
                assert policy!='cold' and expected_plan is None and task_acquisitions==0
                if proposals is None:
                    proposals=history.candidates(retained,goal,40-action_index);batch=episode['challenge_batches'][batch_index];batch_index+=1
                    assert batch=={'current_learning_hash':digest(retained),'history_hashes':history.hashes(),'proposals':proposals}
                    counts['history_batches']+=1
                proposal=proposals[proposal_index];proposal_index+=1;word=proposal['word']
                predicted=list(model.run(word));observed=list(execute(target,word))
                assert req['word']==word and req['predicted']==predicted and res=={'output':observed}
                challenge={'proposed':proposal,'word':word,'predicted':predicted,'observed':observed,
                    'current_learning_hash':digest(retained),'challenge_index':challenge_index+1}
                assert episode['challenges'][challenge_index]==challenge;challenge_index+=1;needs_reset=True
                counts['challenge_queries']+=1;counts['challenge_input_symbols']+=len(word)
                counts['challenge_mismatches']+=int(predicted!=observed)
                if predicted!=observed:
                    trigger_reason={'type':'challenge_mismatch',**challenge};trigger_word=word;trigger_observed=observed
            elif op=='restart':
                assert needs_reset and not violation and pending is None and not recognition_active
                state=target['initial'];progress=0;needs_reset=False;attempt_actions=[];attempt_outputs=[]
            elif op=='step':
                assert not needs_reset and pending is None and not recognition_active and not violation and action_index<40
                assert expected_plan is not None and req['action']==expected_plan[plan_position];plan_position+=1
                pred_state,predicted=model.transitions[pred_state][model.alphabet.index(req['action'])]
                state,actual=target['transitions'][state][req['action']];assert res=={'output':actual}
                violation=actual in goal['forbid'];assert progress<len(goal['require'])
                if not violation and actual==goal['require'][progress]:progress+=1
                action={'action':req['action'],'output':actual,'predicted':predicted,'progress':progress}
                assert episode['actions'][action_index]==action;action_index+=1
                attempt_actions.append(req['action']);attempt_outputs.append(actual)
                counts['prediction_mismatches']+=int(predicted!=actual);counts['execution_actions']+=1
                if predicted!=actual:
                    trigger_reason={'type':'prediction_mismatch','action_index':action_index,**action}
                    trigger_word=attempt_actions.copy();trigger_observed=attempt_outputs.copy()
            elif op=='end_task':
                assert not needs_reset and pending is None and not recognition_active
                assert action_index==len(episode['actions']) and plan_index==len(episode['plans'])
                assert challenge_index==len(episode['challenges']) and progress==episode['final_progress']
                assert recognition_index==len(episode['recognitions']) and switch_index==len(episode['switches'])
                assert episode['history_hashes']==history.hashes() and episode['retained_sha256']==digest(retained)
                success=progress==len(goal['require']);status=episode['status'];assert status==req['status']
                assert success==(status=='success') and violation==(status=='violation')
                if status=='model_conditional_abstention':
                    assert expected_plan is None
                    if policy!='cold' and task_acquisitions==0 and proposals is None:
                        assert history.candidates(retained,goal,40-action_index)==[]
                        assert episode['challenge_batches'][batch_index]=={'current_learning_hash':digest(retained),'history_hashes':history.hashes(),'proposals':[]}
                        batch_index+=1;counts['history_batches']+=1
                    counts['abstentions']+=1;counts['false_abstentions']+=int(oracle(target,goal) is not None)
                assert batch_index==len(episode['challenge_batches'])
                counts['successes']+=int(success);counts['violations']+=int(violation)
        assert task_index==8 and epoch_index==len(epochs)
        assert result['final_retained']==retained and result['final_history_hashes']==history.hashes()
        assert evaluations['recognitions']==recognition_evaluations
        assert evaluations['epochs']==json.loads(json.dumps(epoch_evaluations))
        counts['nonexact_acquired_models']=sum(not e['exact_equivalence']['equivalent'] for e in epoch_evaluations)
        for epoch in epochs:
            feedback=epoch['learning'].get('task_feedback')
            if feedback is None:continue
            counts['feedback_acquisitions']+=1
            source=epoch['feedback_source']
            words=sorted({tuple(source['trigger_word'])}|{tuple(p['word']) for p in source['recognition_failures']},key=lambda w:(len(w),w))
            assert feedback['priority_words']==[list(w) for w in words] and feedback['old_response_labels_loaded']==0
            for word,check in zip(words,feedback['checks']):
                key=(epoch['acquisition'],word);actual=feedback_cache.get(key)
                predicted=list(restored[epoch['acquisition']].run(word))
                assert check=={'word':list(word),'freshly_observed':actual is not None,'observed':actual,'predicted':predicted,'consistent':actual is not None and predicted==actual}
                counts['feedback_words_audited']+=1
            assert feedback['all_consistent']==all(c['consistent'] for c in feedback['checks'])
            for event in epoch['learning']['events']:
                if event['type']=='task_feedback_check':
                    key=(epoch['acquisition'],tuple(event['word']))
                    assert first_seen[key]<=event['query_index'] and event['observed']==feedback_cache[key]
                    assert event['mismatch']==(event['observed']!=event['predicted'])
                    counts['priority_checks_replayed']+=1
        for key in ('successes','violations','abstentions','false_abstentions','execution_actions','prediction_mismatches',
                    'challenge_queries','challenge_input_symbols','challenge_mismatches','recognitions','switches',
                    'nonexact_acquired_models','wrong_provisional_switches','novel_world_recognitions','discrimination_queries','discrimination_symbols','guard_queries','guard_symbols'):
            assert counts[key]==summary[key],(case_id,policy,key,counts[key],summary[key])
        assert summary['end_to_end_queries']==summary['queries']+summary['challenge_queries']+summary['discrimination_queries']+summary['guard_queries']+summary['initial_queries_charged']
        assert summary['end_to_end_input_symbols']==summary['input_symbols']+summary['challenge_input_symbols']+summary['discrimination_symbols']+summary['guard_symbols']+summary['initial_symbols_charged']
        for key,value in counts.items():totals[key]+=value
        totals['physical_acquisition_queries']+=summary['queries'];totals['physical_acquisition_symbols']+=summary['input_symbols']
        totals['models_restored']+=len(epochs)+int(policy!='cold');totals['tasks']+=task_index
    return {'case':case_id,'passed':True,'counts':dict(totals),'goal_achieved':False,
        'scope':'fresh-process deterministic recognition, history, model, action and query replay; not independent replication'}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--case',required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value=audit(Path.cwd(),args.case);write(args.output,value);print(json.dumps(value,indent=2))
