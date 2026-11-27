"""Private worker for the generated phase/latch grammar."""

import json
import sys
from pathlib import Path


cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
alphabet = cfg["alphabet"]
index = {action: i for i, action in enumerate(alphabet)}
transitions = cfg["transitions"]
for line in sys.stdin:
    word = json.loads(line)["word"]
    state = 0
    output = []
    for action in word:
        edge = transitions[state][index[action]]
        output.append(edge["output"])
        state = edge["next"]
    print(json.dumps(output), flush=True)
