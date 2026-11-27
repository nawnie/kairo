"""Goal execution with bounded historical-plan challenges before abstention."""
import json
import random
import sys
from kairo_r11.model import Model
from kairo_r12.transfer import select_seeds
from kairo_r13.screen import ScreenedLearner
from kairo_r15.client import call,digest
from kairo_r15.planner import advance,plan
from .history import History


def main():
    boot=json.loads(sys.stdin.readline());policy=boot['policy'];protocol=boot['protocol']
    artifact=boot.get('retained');epochs=[];episodes=[]
    history=History(protocol['history_limit']);history.add(artifact)
    rng=random.Random(boot['random_seed'])

    def acquire(task,reason,prior):
        acquisition=call('begin_acquisition',task=task)['acquisition']
        seeds={'policy':'cold','access_words':[],'suffixes':[]}
        if prior is not None:
            donor={key:prior[key] for key in ('access_words','distinguishing_suffixes')}
            donor.update(alphabet=prior['model']['alphabet'],learning_sha256=digest(prior))
            seeds=select_seeds({'donors':[donor]},boot['alphabet'],'learned_table',protocol['learning']['control_seed'])
        learned=ScreenedLearner(boot['alphabet'],
            lambda word:call('learn_query',task=task,word=list(word))['output'],
            protocol['learning'],seeds,protocol['screening_query_budget']).run()
        call('end_acquisition',task=task,queries=learned['queries'],symbols=learned['input_symbols'])
        epochs.append({'acquisition':acquisition,'task':task,'reason':reason,
            'parent_sha256':digest(prior) if prior else None,'learning_sha256':digest(learned),
            'seeds':seeds,'learning':learned})
        history.add(learned);call('restart',task=task)
        return learned

    for task in boot['tasks']:
        tid=task['id'];goal=task['goal'];call('start_task',task=tid)
        actions=[];plans=[];challenges=[];batches=[];repairs=0;progress=0;status=None
        if policy=='cold':artifact=acquire(tid,{'type':'cold'},None)
        while status is None:
            if not artifact or artifact['model'] is None:status='no_model';break
            model=Model.from_dict(artifact['model'])
            word=plan(model,goal,protocol['action_budget']-len(actions))
            plans.append({'learning_sha256':digest(artifact),'actions':word})
            if word is None:
                disagreement=None
                if policy in ('history','random_shapes') and repairs<protocol['repair_limit']:
                    proposals=history.candidates(artifact,goal,protocol['action_budget']-len(actions))
                    batches.append({'current_learning_hash':digest(artifact),'history_hashes':history.hashes(),'proposals':proposals})
                    symbols=0;issued=0
                    for proposal in proposals:
                        probe=proposal['word']
                        if issued>=protocol['challenge_queries'] or symbols+len(probe)>protocol['challenge_symbols']:break
                        if policy=='random_shapes':probe=[rng.choice(boot['alphabet']) for _ in probe]
                        predicted=list(model.run(probe))
                        observed=call('challenge_query',task=tid,word=probe,predicted=predicted)['output']
                        record={'proposed':proposal,'word':probe,'predicted':predicted,'observed':observed,
                            'current_learning_hash':digest(artifact),'challenge_index':len(challenges)+1}
                        challenges.append(record);issued+=1;symbols+=len(probe)
                        if observed!=predicted:disagreement=record;break
                    if disagreement is not None:
                        repairs+=1;artifact=acquire(tid,{'type':'challenge_mismatch',**disagreement},artifact)
                        progress=0;continue
                    if issued:call('restart',task=tid);progress=0
                status='model_conditional_abstention';break
            state=0;needs_replan=False
            for action in word:
                state,predicted=model.transitions[state][model.alphabet.index(action)]
                output=call('step',task=tid,action=action)['output']
                progress,violation=advance(goal,progress,output)
                event={'action':action,'output':output,'predicted':predicted,'progress':progress};actions.append(event)
                if violation or progress==len(goal['require']):status='violation' if violation else 'success';break
                if output!=predicted and policy!='cold' and repairs<protocol['repair_limit']:
                    repairs+=1;artifact=acquire(tid,{'type':'prediction_mismatch','action_index':len(actions),**event},artifact)
                    progress=0;needs_replan=True;break
            if needs_replan:continue
            status=status or ('success' if progress==len(goal['require']) else 'plan_failed')
        episodes.append({'task':tid,'status':status,'actions':actions,'plans':plans,'repairs':repairs,
            'final_progress':progress,'retained_sha256':digest(artifact) if artifact else None,
            'challenges':challenges,'challenge_batches':batches,'history_hashes':history.hashes()})
        call('end_task',task=tid,status=status)
    print(json.dumps({'op':'result','result':{'policy':policy,'episodes':episodes,'epochs':epochs,
        'final_retained':artifact,'final_history_hashes':history.hashes()}}),flush=True)


if __name__=='__main__':main()
