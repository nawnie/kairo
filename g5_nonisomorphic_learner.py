import itertools, json, sys
from pathlib import Path

public = json.loads(Path(sys.argv[1]).read_text()); labels = public["labels"]
known = []; attempts = 0
while len(known) < len(labels):
    found = None
    for label in labels:
        if label in known: continue
        candidate = known + [label]; attempts += 1
        print(json.dumps({"candidate": candidate}), flush=True)
        reply = json.loads(sys.stdin.readline())
        if reply.get("prefix_ok"):
            found = label; break
    if found is None: break
    known.append(found)
print(json.dumps({"candidate": known or None, "attempts": attempts}), flush=True)
