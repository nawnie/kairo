import json
import sys

config = json.loads(sys.stdin.readline())
alphabet = config['alphabet']
transitions = config['transitions']
accepting = set(config['accepting'])
index = {a: i for i, a in enumerate(alphabet)}
for line in sys.stdin:
    word = json.loads(line)
    state = 0
    for action in word:
        state = transitions[state][index[action]]
    print(json.dumps(state in accepting), flush=True)
