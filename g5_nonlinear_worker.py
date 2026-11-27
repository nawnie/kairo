import json, sys
from pathlib import Path

c = json.loads(Path(sys.argv[1]).read_text()); family = c["family"]; labels = c["labels"]
def valid(seq):
    if family == "table": return len(seq) == 3 and seq[0] == "create" and seq[2] == "publish" and seq[1] in ("write", "bulk_write")
    if family == "queue": return seq == ["enqueue", "enqueue", "seal", "drain", "close"]
    return seq in (["start", "branch_l", "join_l", "finish"], ["start", "branch_r", "join_r", "finish"])
for line in sys.stdin:
    req = json.loads(line); roles = [labels[x] for x in req["candidate"]]; complete = valid(roles)
    if complete: Path(c["artifact"]).write_text(json.dumps({"family": family, "complete": True, "signature": roles}, sort_keys=True) + "\n")
    print(json.dumps({"complete": complete}), flush=True)
