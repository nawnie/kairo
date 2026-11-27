"""Learner process: reads only alphabet/config and responses to its own queries."""
import json
import sys

from .learn import Learner,BudgetExceeded


def query(word):
    print(json.dumps({'op':'query','word':word}),flush=True)
    response=json.loads(sys.stdin.readline())
    if response.get('error')=='budget_exhausted': raise BudgetExceeded()
    if 'output' not in response: raise ValueError('query response lacks observations')
    return response['output']


def main():
    init=json.loads(sys.stdin.readline())
    result=Learner(init['alphabet'],query,init['protocol']).run()
    print(json.dumps({'op':'result','result':result}),flush=True)


if __name__=='__main__': main()
