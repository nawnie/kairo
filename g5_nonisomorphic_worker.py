import json, sys
from pathlib import Path

config = json.loads(Path(sys.argv[1]).read_text())
labels, order = config["labels"], tuple(config["order"])
for line in sys.stdin:
    request = json.loads(line); candidate = request["candidate"]
    prefix_ok = len(candidate) <= len(order) and all(labels[x] == role for x, role in zip(candidate, order))
    saved = prefix_ok and len(candidate) == len(order)
    if saved: Path(config["artifact"]).write_text(json.dumps(config["value"], sort_keys=True) + "\n")
    print(json.dumps({"prefix_ok": prefix_ok, "saved": saved}), flush=True)
