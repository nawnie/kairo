"""Frozen donor-only N1 tuning followed by fresh-family evaluation."""
from __future__ import annotations
import hashlib,json,math,random
from pathlib import Path
from n1_independent_optimizer_replay import MLP, family, pattern_encode, pattern_vocab, trace_encode
ROOT=Path(__file__).resolve().parent
OUT=ROOT/"verification"/"AUDIT_N1_PREREGISTERED_TUNING.json"
DONOR=[([],"start"),(["a"],"new"),(["a","a"],"repeat"),(["a","b"],"new"),(["a","b","a"],"return"),(["a","b","c"],"all_new3"),(["a","b","c","a"],"revisit4"),(["a","b","c","d"],"all_new4")]
GRID=[(h,e,r) for h in (8,16,24) for e in (4,8,12) for r in (.02,.05,.08)]
def truth(w):
    if len(w)==1:return "new"
    if len(set(w))==1:return "repeat"
    if len(w)==3 and w[0]==w[2]:return "return"
    if len(w)==3 and len(set(w))==3:return "all_new3"
    if len(w)==4 and w[0]==w[3]:return "revisit4"
    if len(w)==4 and len(set(w))==4:return "all_new4"
    return "new"
def ce(model,samples,targets):
    return sum(-math.log(max(model.forward(x)[1][t],1e-15)) for x,t in zip(samples,targets))/len(targets)
def train_pair(cfg,seed,alphabet,vocab,labels,targets):
    h,e,r=cfg; raw=MLP(len(alphabet)*4+1,h,len(labels),seed+9800); structured=MLP(len(vocab)+1,h,len(labels),seed+9800)
    rx=[trace_encode(w,alphabet) for w,_ in DONOR]; sx=[pattern_encode(w,vocab) for w,_ in DONOR]
    raw.train(rx,targets,e,r); structured.train(sx,targets,e,r)
    return raw,structured,ce(raw,rx,targets),ce(structured,sx,targets)
def main():
    labels=tuple(sorted({y for _,y in DONOR})); targets=[labels.index(y) for _,y in DONOR]; alphabet=list("abcdefghijklmnop"); vocab=pattern_vocab(); tuning=[]
    for h,e,r in GRID:
        losses=[]
        for seed in range(4):
            _,_,rc,sc=train_pair((h,e,r),seed,alphabet,vocab,labels,targets); losses.append({"seed":seed,"raw_ce":rc,"structured_ce":sc,"mean_ce":(rc+sc)/2})
        tuning.append({"hidden":h,"epochs":e,"learning_rate":r,"seed_losses":losses,"mean_ce":sum(x["mean_ce"] for x in losses)/len(losses)})
    chosen=min(tuning,key=lambda x:(x["mean_ce"],x["hidden"],x["epochs"],x["learning_rate"]))
    cfg=(chosen["hidden"],chosen["epochs"],chosen["learning_rate"]); rows=[]
    for fs in range(62001,62021):
        held=family(fs); words=[w for w,_ in held]; expected=[truth(w) for w in words]
        for seed in range(10):
            raw,structured,_,_=train_pair(cfg,seed,alphabet,vocab,labels,targets)
            rp=[labels[raw.predict(trace_encode(w,alphabet))] for w in words]; sp=[labels[structured.predict(pattern_encode(w,vocab))] for w in words]
            ra=sum(a==b for a,b in zip(rp,expected))/len(expected); sa=sum(a==b for a,b in zip(sp,expected))/len(expected)
            rows.append({"family_seed":fs,"seed":seed,"expected":expected,"raw_predictions":rp,"structured_predictions":sp,"raw_accuracy":ra,"structured_accuracy":sa})
    out={"schema":"kairo.n1.preregistered.tuning.v1","protocol":"N1_PREREGISTERED_TUNING_PROTOCOL.md","grid_count":len(GRID),"tuning":tuning,"selected_configuration":{"hidden":cfg[0],"epochs":cfg[1],"learning_rate":cfg[2]},"family_seeds":list(range(62001,62021)),"optimizer_seeds":list(range(10)),"paired_runs":len(rows),"rows":rows,"raw_mean":sum(x["raw_accuracy"] for x in rows)/len(rows),"structured_mean":sum(x["structured_accuracy"] for x in rows)/len(rows),"structured_wins":sum(x["structured_accuracy"]>x["raw_accuracy"] for x in rows),"structured_losses":sum(x["structured_accuracy"]<x["raw_accuracy"] for x in rows),"ties":sum(x["structured_accuracy"]==x["raw_accuracy"] for x in rows),"heldout_used_for_selection":False,"promotion_authorized":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    OUT.write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("grid_count","selected_configuration","paired_runs","raw_mean","structured_mean","structured_wins","structured_losses","ties")},sort_keys=True))
if __name__=="__main__":main()
