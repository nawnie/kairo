import itertools, json, sys
from pathlib import Path

p = json.loads(Path(sys.argv[1]).read_text()); labels = p["labels"]; attempts = 0
for n in range(1, p["max_length"] + 1):
    for candidate in itertools.product(labels, repeat=n):
        attempts += 1; print(json.dumps({"candidate": candidate}), flush=True); reply = json.loads(sys.stdin.readline())
        if reply.get("complete"):
            print(json.dumps({"candidate": candidate, "attempts": attempts}), flush=True); raise SystemExit
print(json.dumps({"candidate": None, "attempts": attempts}), flush=True)
