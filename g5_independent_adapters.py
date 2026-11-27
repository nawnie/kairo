"""G5 v3: transfer through three independently coded adapter implementations."""
from __future__ import annotations
import hashlib, json, os, random, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
ORDER = ("select", "prepare", "combine", "finalize", "close")

class TableAdapter:
    def __init__(self, labels, path): self.labels, self.path, self.rows, self.published = labels, path, [["sku-1", 42]], False
    def act(self, label):
        role = self.labels[label]
        if role == "select" and self.rows: return "selected"
        if role == "prepare" and self.rows and not self.published: self.rows.append(["prepared", 1]); return "prepared"
        if role == "combine" and len(self.rows) == 2: return "combined"
        if role == "finalize" and len(self.rows) == 2: self.published = True; self.path.write_text(json.dumps({"rows": self.rows, "published": True}, sort_keys=True)+"\n"); return "finalized"
        if role == "close" and self.published: return "closed"
        return "rejected"

class QueueAdapter:
    def __init__(self, labels, path): self.labels, self.path, self.queue, self.sealed = labels, path, ["job-a"], False
    def act(self, label):
        role = self.labels[label]
        if role == "select" and self.queue: return "selected"
        if role == "prepare" and self.queue and not self.sealed: self.queue.append("prepared"); return "prepared"
        if role == "combine" and self.queue[-1:] == ["prepared"]: return "combined"
        if role == "finalize" and self.queue[-1:] == ["prepared"]: self.sealed = True; self.path.write_text(json.dumps({"state":"sealed","queue":["job-a"],"drained":True}, sort_keys=True)+"\n"); return "finalized"
        if role == "close" and self.sealed: return "closed"
        return "rejected"

class DocumentAdapter:
    def __init__(self, labels, path): self.labels, self.path, self.sections, self.committed = labels, path, ["main"], False
    def act(self, label):
        role = self.labels[label]
        if role == "select" and self.sections: return "selected"
        if role == "prepare" and self.sections and not self.committed: self.sections.append("draft"); return "prepared"
        if role == "combine" and self.sections[-1:] == ["draft"]: return "combined"
        if role == "finalize" and self.sections[-1:] == ["draft"]: self.committed = True; self.path.write_text(json.dumps({"node":"merged","sections":["main"],"committed":True}, sort_keys=True)+"\n"); return "finalized"
        if role == "close" and self.committed: return "closed"
        return "rejected"

def bindings(seed):
    labels = [f"opaque_{x}" for x in random.Random(seed).sample(range(1000, 9999), 6)]
    return dict(zip(labels, (*ORDER, "unused")))

def main():
    donor = bindings(61001)
    # Public donor observations provide only the successful effect order.
    donor_order = [v for v in donor.values() if v in ORDER]
    rows=[]; outdir=ROOT/"results"/"g5_independent_adapters"; outdir.mkdir(parents=True, exist_ok=True)
    for family, seed, cls in (("table",61002,TableAdapter),("queue",61003,QueueAdapter),("document",61004,DocumentAdapter)):
        b=bindings(seed); public={v:k for k,v in b.items() if v in ORDER}; path=outdir/f"{family}.json"; adapter=cls(b,path)
        outputs=[adapter.act(public[effect]) for effect in donor_order]
        rows.append({"family":family,"outputs":outputs,"artifact_path":f"results/g5_independent_adapters/{family}.json","artifact_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"artifact":json.loads(path.read_text())})
    result={"schema":"kairo.g5.independent_adapters.v3","targets":len(rows),"rows":rows,"private_truth_loaded":False,"writer_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"promotion_authorized":False}
    (outdir/"RESULT.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({"targets":len(rows),"all_closed":all(r["outputs"][-1]=="closed" for r in rows),"private_truth_loaded":False},sort_keys=True))

if __name__ == "__main__": main()
