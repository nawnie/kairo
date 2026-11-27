"""G4 matched key-ablation: explicit context keys versus signature-only memory."""
from __future__ import annotations
import hashlib, json, random
from pathlib import Path
ROOT=Path(__file__).resolve().parent
class Keyed:
    def __init__(self): self.memory={}
    def observe(self, context, signature, path): self.memory[context]=(tuple(signature),tuple(path))
    def replay(self, context, signature):
        item=self.memory.get(context); return item[1] if item and item[0]==tuple(signature) else None
class Unkeyed:
    def __init__(self): self.memory={}; self.conflicts=set()
    def observe(self, context, signature, path):
        signature=tuple(signature); prior=self.memory.get(signature)
        if prior is not None and prior!=tuple(path): self.conflicts.add(signature)
        else: self.memory[signature]=tuple(path)
    def replay(self, context, signature): return None if tuple(signature) in self.conflicts else self.memory.get(tuple(signature))
def main():
    rows=[]
    for seed in range(51001,51011):
        rng=random.Random(seed); signature=(f"sig_{rng.randrange(1000)}","stable"); a=tuple(rng.choice("LR") for _ in range(2)); b=tuple("R" if x=="L" else "L" for x in a)
        keyed=Keyed(); unkeyed=Unkeyed(); keyed.observe("A",signature,a); keyed.observe("B",signature,b); unkeyed.observe("A",signature,a); unkeyed.observe("B",signature,b)
        rows.append({"seed":seed,"keyed_A":keyed.replay("A",signature),"keyed_B":keyed.replay("B",signature),"unkeyed_A":unkeyed.replay("A",signature),"unkeyed_B":unkeyed.replay("B",signature),"expected_A":a,"expected_B":b})
    out={"schema":"kairo.g4.key.ablation.v1","rows":rows,"keyed_replays_passed":all(r["keyed_A"]==r["expected_A"] and r["keyed_B"]==r["expected_B"] for r in rows),"unkeyed_confusion_or_abstention":all(r["unkeyed_A"] is None and r["unkeyed_B"] is None for r in rows),"families":len(rows),"promotion_authorized":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"finding":"Matched key ablation shows retention is carried by explicit context keys; signature-only memory abstains on collisions. This diagnoses keyed lookup, not transferable continual learning."}
    (ROOT/"verification/AUDIT_G4_KEY_ABLATION.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("families","keyed_replays_passed","unkeyed_confusion_or_abstention","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
