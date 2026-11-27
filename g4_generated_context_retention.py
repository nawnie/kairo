"""Generated multi-family G4 context-retention probe with explicit costs."""
import hashlib, json, random
from collections import OrderedDict
from pathlib import Path

ROOT=Path(__file__).resolve().parent

class SignatureLearner:
    def __init__(self, capacity=2):
        self.capacity=capacity; self.context_signature={}; self.paths=OrderedDict(); self.ambiguous=set(); self.acquisition_queries=0
    def acquire(self, context, signature, path):
        signature=tuple(signature); path=tuple(path); self.acquisition_queries+=1; self.context_signature[context]=signature
        old=self.paths.get(signature)
        if old is not None and old != path: self.ambiguous.add(signature)
        elif signature not in self.ambiguous: self.paths[signature]=path
        self.paths.move_to_end(signature)
        while len(self.paths)>self.capacity: self.paths.popitem(last=False)
    def replay(self, context):
        sig=self.context_signature.get(context)
        if sig in self.ambiguous: return None
        value=self.paths.get(sig)
        if value is not None: self.paths.move_to_end(sig)
        return value

def family(seed):
    rng=random.Random(seed); alphabet=list("abcdef"); rng.shuffle(alphabet)
    return {"A":(f"mode_{alphabet[0]}",f"shape_{alphabet[1]}"),"B":(f"mode_{alphabet[2]}",f"shape_{alphabet[3]}"),"C":(f"mode_{alphabet[4]}",f"shape_{alphabet[5]}")}

def run_one(seed):
    sig=family(seed); paths={"A":("L",),"B":("R",),"C":("L",)}; contexts={k:f"ctx_{seed}_{k}_{random.Random(seed+ord(k)).randrange(100000)}" for k in sig}
    learner=SignatureLearner(2); rows=[]
    def row(label, context, expected, acquire):
        if acquire: learner.acquire(context,sig[label],paths[label])
        got=learner.replay(context); rows.append({"step":label,"context":context,"expected":expected,"replayed":got,"acquire":acquire,"passed":got==expected,"memory":list(learner.paths),"acquisition_queries":learner.acquisition_queries,"replay_actions":len(got or ()),"validation_queries":1})
    row("A",contexts["A"],paths["A"],True); row("B",contexts["B"],paths["B"],True); row("A",contexts["A"],paths["A"],False); row("C",contexts["C"],paths["C"],True); row("A",contexts["A"],paths["A"],False)
    conflict=f"ctx_{seed}_D_conflict"; learner.acquire(conflict,sig["A"],("R",)); conflict_got=learner.replay(conflict)
    rows.append({"step":"conflict","context":conflict,"expected":None,"replayed":conflict_got,"acquire":True,"passed":conflict_got is None,"memory":list(learner.paths),"acquisition_queries":learner.acquisition_queries,"replay_actions":0,"validation_queries":1,"expected_behavior":"abstain_on_conflict"})
    return {"seed":seed,"signatures":sig,"rows":rows,"a_after_b_c":rows[4]["passed"],"conflict_abstained":rows[5]["passed"],"acquisition_queries":learner.acquisition_queries,"cost_units":{"acquisition_query":1,"replay_action":1,"validation_query":1}}

def main():
    rows=[run_one(98100+i) for i in range(8)]
    out={"schema":"kairo.g4.generated.context.retention.v1","families":len(rows),"rows":rows,"all_a_after_b_c":all(x["a_after_b_c"] for x in rows),"all_conflict_abstained":all(x["conflict_abstained"] for x in rows),"promotion_authorized":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"interpretation":"Generated opaque context descriptors retain return-A after B/C under capacity two and abstain on conflicting signatures. This remains descriptor-keyed retention, not context-independent continual learning."}
    (ROOT/"verification"/"AUDIT_G4_GENERATED_CONTEXT_RETENTION.json").write_text(json.dumps(out,indent=2)+"\n")
    print(json.dumps({k:out[k] for k in ("families","all_a_after_b_c","all_conflict_abstained","promotion_authorized")},sort_keys=True))
if __name__=="__main__": main()
