"""Frozen N1 follow-up on fresh renamed history-4 families."""
from __future__ import annotations
import hashlib, json, random
from pathlib import Path
from kairo_n0.structured import PatternHead
from kairo_r44.backprop import TraceHead

ROOT=Path(__file__).resolve().parent
DONOR=[([],"start"),(["a"],"new"),(["a","a"],"repeat"),(["a","b"],"new"),(["a","b","a"],"return"),(["a","b","c"],"all_new3"),(["a","b","c","a"],"revisit4"),(["a","b","c","d"],"all_new4")]
def family(seed):
    x,y,z,w=random.Random(seed).sample(list("fghijklmnop"),4)
    return [([x],"new"),([x,x],"repeat"),([x,y,x],"return"),([x,y,z],"all_new3"),([x,y,z,x],"revisit4"),([x,y,z,w],"all_new4")]
def score(head, rows): return sum(head.predict(word)["label"]==label for word,label in rows)/len(rows)
def main():
    rows=[]
    for fs in range(41001,41016):
        heldout=family(fs)
        for seed in range(8):
            raw=TraceHead(list("abcdefghijklmnop"),history=4,hidden_size=16,seed=seed+7600); raw.fit(DONOR,epochs=12,learning_rate=.05)
            structured=PatternHead(history=4,hidden_size=16,seed=seed+7600); structured.fit(DONOR,epochs=12,learning_rate=.05)
            rows.append({"family_seed":fs,"seed":seed,"heldout_words":[w for w,_ in heldout],"expected":[y for _,y in heldout],"raw_predictions":[raw.predict(w)["label"] for w,_ in heldout],"structured_predictions":[structured.predict(w)["label"] for w,_ in heldout],"raw_accuracy":score(raw,heldout),"structured_accuracy":score(structured,heldout)})
    out={"schema":"kairo.n1.preregistered.followup.v1","protocol":"N1_PREREGISTERED_FOLLOWUP_PROTOCOL.md","configuration":{"history":4,"hidden_size":16,"epochs":12,"learning_rate":.05,"optimizer_seeds":list(range(8)),"family_seeds":list(range(41001,41016))},"rows":rows,"paired_runs":len(rows),"raw_mean":sum(r["raw_accuracy"] for r in rows)/len(rows),"structured_mean":sum(r["structured_accuracy"] for r in rows)/len(rows),"structured_wins":sum(r["structured_accuracy"]>r["raw_accuracy"] for r in rows),"ties":sum(r["structured_accuracy"]==r["raw_accuracy"] for r in rows),"promotion_authorized":False,"source_sha256":{"experiment":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"structured":hashlib.sha256((ROOT/"kairo_n0/structured.py").read_bytes()).hexdigest(),"backprop":hashlib.sha256((ROOT/"kairo_r44/backprop.py").read_bytes()).hexdigest()}}
    (ROOT/"verification/AUDIT_N1_PREREGISTERED_FOLLOWUP.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("paired_runs","raw_mean","structured_mean","structured_wins","ties","promotion_authorized")},sort_keys=True))
if __name__=="__main__": main()
