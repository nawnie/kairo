import json
import sys
from kairo_r11.learn import BudgetExceeded
from .allocate import AllocatingLearner


def main():
    bootstrap=json.loads(sys.stdin.readline())
    def query(word):
        print(json.dumps({'op':'query','word':word}),flush=True)
        response=json.loads(sys.stdin.readline())
        if 'error' in response:raise BudgetExceeded()
        return response['output']
    learner=AllocatingLearner(bootstrap['alphabet'],query,bootstrap['protocol'],bootstrap['seeds'],
                              bootstrap['policy'],bootstrap['config'])
    print(json.dumps({'op':'result','result':learner.run()}),flush=True)


if __name__=='__main__':main()
