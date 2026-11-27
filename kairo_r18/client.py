"""Goal execution with bounded historical-plan challenges before abstention."""
import json
import random
import sys
from kairo_r11.model import Model
from kairo_r12.transfer import select_seeds
from kairo_r13.screen import ScreenedLearner
from kairo_r15.client import call,digest
from kairo_r15.planner import advance,plan
from kairo_r16.history import History
from kairo_r17.recognize import recognize
from .feedback import FeedbackLearner


def main():
    boot=json.loads(sys.stdin.readline());policy=boot['policy'];protocol=boot['protocol']
    artifact=boot.get('retained');epochs=[];episodes=[]
    history=History(protocol['history_limit']);history.add(artifact)
    rng=random.Random(boot['random_seed'])

    def acquire(task,reason,prior,feedback_source=None):
        acquisition=call('begin_acquisition',task=task)['acquisition']
        seeds={'policy':'cold','access_words':[],'suffixes':[]}
        if prior is not None:
            donor={key:prior[key] for key in ('access_words','distinguishing_suffixes')}
            donor.update(alphabet=prior['model']['alphabet'],learning_sha256=digest(prior))
            seeds=select_seeds({'donors':[donor]},boot['alphabet'],'learned_table',protocol['learning']['control_seed'])
        learner_type=FeedbackLearner if feedback_source is not None else ScreenedLearner
        extra=([feedback_source['trigger_word']]+[r['word'] for r in feedback_source['recognition_failures']],) if feedback_source is not None else ()
        learned=learner_type(boot['alphabet'],
            lambda word:call('learn_query',task=task,word=list(word))['output'],
            protocol['learning'],seeds,protocol['screening_query_budget'],*extra).run()
        call('end_acquisition',task=task,queries=learned['queries'],symbols=learned['input_symbols'])
        epochs.append({'acquisition':acquisition,'task':task,'reason':reason,
            'parent_sha256':digest(prior) if prior else None,'learning_sha256':digest(learned),
            'seeds':seeds,'learning':learned})
        if feedback_source is not None:epochs[-1]['feedback_source']=feedback_source
        history.add(learned);call('restart',task=task)
        return learned

    def resolve(task,reason,prior,word,outputs,goal,remaining):
        nonlocal repairs
        if policy in ('discriminate','guarded','feedback') and len(recognitions)<protocol['recognition_limit']:
            call('begin_recognition',task=task)
            chosen,record=recognize(history.artifacts,goal,remaining,word,outputs,
                lambda kind,probe:call('recognition_query',task=task,kind=kind,word=probe)['output'],
                protocol,policy in ('guarded','feedback'))
            record.update(task=task,prior_hash=digest(prior),reason=reason,remaining_actions=remaining)
            recognitions.append(record)
            call('end_recognition',task=task,selected_hash=record['selected_hash'],status=record['status'])
            if chosen is not None:
                switches.append({'from_hash':digest(prior),'to_hash':digest(chosen),
                    'recognition_index':len(recognitions),'task':task})
                call('restart',task=task)
                return chosen
        repairs+=1
        feedback_source=None
        if policy=='feedback':
            failures=[p for r in recognitions for p in r['probes'] if p['kind']=='guard' and any(v!=p['observed'] for v in p['predictions'].values())]
            feedback_source={'trigger_word':list(word),'trigger_observed':list(outputs),'recognition_failures':failures}
        return acquire(task,reason,prior,feedback_source)

    for task in boot['tasks']:
        tid=task['id'];goal=task['goal'];call('start_task',task=tid)
        actions=[];plans=[];challenges=[];batches=[];recognitions=[];switches=[];repairs=0;progress=0;status=None
        attempt_actions=[];attempt_outputs=[]
        if policy=='cold':artifact=acquire(tid,{'type':'cold'},None)
        while status is None:
            if not artifact or artifact['model'] is None:status='no_model';break
            model=Model.from_dict(artifact['model'])
            word=plan(model,goal,protocol['action_budget']-len(actions))
            plans.append({'learning_sha256':digest(artifact),'actions':word})
            if word is None:
                disagreement=None
                if policy in ('history','discriminate','guarded','feedback') and repairs<protocol['repair_limit']:
                    proposals=history.candidates(artifact,goal,protocol['action_budget']-len(actions))
                    batches.append({'current_learning_hash':digest(artifact),'history_hashes':history.hashes(),'proposals':proposals})
                    symbols=sum(len(c['word']) for c in challenges);issued=len(challenges)
                    for proposal in proposals:
                        probe=proposal['word']
                        if issued>=protocol['challenge_queries'] or symbols+len(probe)>protocol['challenge_symbols']:break
                        # R17 uses learned historical proposals unchanged.
                        predicted=list(model.run(probe))
                        observed=call('challenge_query',task=tid,word=probe,predicted=predicted)['output']
                        record={'proposed':proposal,'word':probe,'predicted':predicted,'observed':observed,
                            'current_learning_hash':digest(artifact),'challenge_index':len(challenges)+1}
                        challenges.append(record);issued+=1;symbols+=len(probe)
                        if observed!=predicted:disagreement=record;break
                    if disagreement is not None:
                        artifact=resolve(tid,{'type':'challenge_mismatch',**disagreement},artifact,disagreement['word'],disagreement['observed'],goal,protocol['action_budget']-len(actions))
                        progress=0;attempt_actions=[];attempt_outputs=[];continue
                    if issued:call('restart',task=tid);progress=0
                status='model_conditional_abstention';break
            state=0;needs_replan=False
            for action in word:
                state,predicted=model.transitions[state][model.alphabet.index(action)]
                output=call('step',task=tid,action=action)['output']
                progress,violation=advance(goal,progress,output)
                event={'action':action,'output':output,'predicted':predicted,'progress':progress};actions.append(event)
                attempt_actions.append(action);attempt_outputs.append(output)
                if violation or progress==len(goal['require']):status='violation' if violation else 'success';break
                if output!=predicted and policy!='cold' and repairs<protocol['repair_limit']:
                    artifact=resolve(tid,{'type':'prediction_mismatch','action_index':len(actions),**event},artifact,attempt_actions,attempt_outputs,goal,protocol['action_budget']-len(actions))
                    progress=0;attempt_actions=[];attempt_outputs=[];needs_replan=True;break
            if needs_replan:continue
            status=status or ('success' if progress==len(goal['require']) else 'plan_failed')
        episodes.append({'task':tid,'status':status,'actions':actions,'plans':plans,'repairs':repairs,
            'final_progress':progress,'retained_sha256':digest(artifact) if artifact else None,
            'challenges':challenges,'challenge_batches':batches,'history_hashes':history.hashes(),
            'recognitions':recognitions,'switches':switches})
        call('end_task',task=tid,status=status)
    print(json.dumps({'op':'result','result':{'policy':policy,'episodes':episodes,'epochs':epochs,
        'final_retained':artifact,'final_history_hashes':history.hashes()}}),flush=True)


if __name__=='__main__':main()
