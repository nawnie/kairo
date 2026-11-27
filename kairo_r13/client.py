import json
import sys
from kairo_r11.learn import BudgetExceeded
from kairo_r12.compact import CompactLearner
from .screen import ScreenedLearner


def main():
    bootstrap=json.loads(sys.stdin.readline())
    def query(word):
        print(json.dumps({'op':'query','word':word}),flush=True)
        response=json.loads(sys.stdin.readline())
        if 'error' in response:raise BudgetExceeded()
        return response['output']
    if bootstrap['policy'].startswith('screened_'):
        learner=ScreenedLearner(bootstrap['alphabet'],query,bootstrap['protocol'],bootstrap['seeds'],bootstrap['screening_budget'])
    else:learner=CompactLearner(bootstrap['alphabet'],query,bootstrap['protocol'],bootstrap['seeds'])
    print(json.dumps({'op':'result','result':learner.run()}),flush=True)


if __name__=='__main__':main()
