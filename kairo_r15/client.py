"""Persistent agent. No environment, evaluator or private schedule imports."""
import hashlib
import json
import random
import sys
from kairo_r11.learn import BudgetExceeded
from kairo_r11.model import Model
from kairo_r12.transfer import select_seeds
from kairo_r13.screen import ScreenedLearner
from .planner import advance, plan


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def call(op, **fields):
    print(json.dumps({'op': op, **fields}), flush=True)
    response = json.loads(sys.stdin.readline())
    if 'error' in response:
        if response['error'] == 'budget_exhausted':
            raise BudgetExceeded()
        raise RuntimeError(response['error'])
    return response


def main():
    boot = json.loads(sys.stdin.readline()); policy = boot['policy']; protocol = boot['protocol']
    artifact = boot.get('retained'); epochs = []; episodes = []
    rng = random.Random(protocol['random_action_seed'])

    def acquire(task, reason, prior):
        acquisition = call('begin_acquisition', task=task)['acquisition']
        seeds = {'policy': 'cold', 'access_words': [], 'suffixes': []}
        if prior is not None:
            donor = {key: prior[key] for key in ('access_words', 'distinguishing_suffixes')}
            donor.update(alphabet=prior['model']['alphabet'], learning_sha256=digest(prior))
            seeds = select_seeds({'donors': [donor]}, boot['alphabet'], 'learned_table', protocol['learning']['control_seed'])
        learner = ScreenedLearner(boot['alphabet'],
            lambda word: call('learn_query', task=task, word=list(word))['output'],
            protocol['learning'], seeds, protocol['screening_query_budget'])
        learned = learner.run()
        call('end_acquisition', task=task, queries=learned['queries'], symbols=learned['input_symbols'])
        epochs.append({'acquisition': acquisition, 'task': task, 'reason': reason,
            'parent_sha256': digest(prior) if prior else None, 'learning_sha256': digest(learned),
            'seeds': seeds, 'learning': learned})
        call('restart', task=task)
        return learned

    for task in boot['tasks']:
        tid = task['id']; goal = task['goal']; call('start_task', task=tid)
        actions = []; plans = []; repairs = 0; progress = 0; status = None
        if policy == 'cold':
            artifact = acquire(tid, {'type': 'cold'}, None)
        if policy == 'random':
            while len(actions) < protocol['action_budget']:
                action = rng.choice(boot['alphabet']); output = call('step', task=tid, action=action)['output']
                progress, violation = advance(goal, progress, output)
                actions.append({'action': action, 'output': output, 'predicted': None, 'progress': progress})
                if violation or progress == len(goal['require']):
                    status = 'violation' if violation else 'success'; break
            status = status or 'action_budget_exhausted'
        else:
            while status is None:
                if not artifact or artifact['model'] is None:
                    status = 'no_model'; break
                model = Model.from_dict(artifact['model'])
                word = plan(model, goal, protocol['action_budget'] - len(actions))
                plans.append({'learning_sha256': digest(artifact), 'actions': word})
                if word is None:
                    status = 'model_conditional_abstention'; break
                state = 0; needs_replan = False
                for action in word:
                    state, predicted = model.transitions[state][model.alphabet.index(action)]
                    output = call('step', task=tid, action=action)['output']
                    progress, violation = advance(goal, progress, output)
                    event = {'action': action, 'output': output, 'predicted': predicted, 'progress': progress}
                    actions.append(event)
                    if violation or progress == len(goal['require']):
                        status = 'violation' if violation else 'success'; break
                    if output != predicted and policy == 'repair' and repairs < protocol['repair_limit']:
                        repairs += 1
                        artifact = acquire(tid, {'type': 'prediction_mismatch', 'action_index': len(actions), **event}, artifact)
                        progress = 0; needs_replan = True; break
                if needs_replan:
                    continue
                status = status or ('success' if progress == len(goal['require']) else 'plan_failed')
        episode = {'task': tid, 'status': status, 'actions': actions, 'plans': plans, 'repairs': repairs,
            'final_progress': progress, 'retained_sha256': digest(artifact) if artifact else None}
        call('end_task', task=tid, status=status)
        episodes.append(episode)
    print(json.dumps({'op': 'result', 'result': {'policy': policy, 'episodes': episodes, 'epochs': epochs,
        'final_retained': artifact}}), flush=True)


if __name__ == '__main__':
    main()
