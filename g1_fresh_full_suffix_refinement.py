"""G1 diagnostic: systematic all-action suffix expansion, oracle-blind."""
from __future__ import annotations
import hashlib,json
from itertools import product
from pathlib import Path
from kairo_r11.model import Model
from g1_fresh_current_learner import TwoBranch
ROOT=Path(__file__).resolve().parent
def order(words): return sorted(words,key=lambda w:(len(w),w))
def main():
    ops=("begin","left","right","fork","merge","commit","inspect","close")
    case={"bindings":{f"fresh_{i}":ops[i] for i in range(8)}}; target=TwoBranch(case)
    alphabet=tuple(sorted(case["bindings"])); cache={():()}; prefixes={()}; suffixes={tuple([a]) for a in alphabet}; queries=symbols=0; events=[]; cap=25000; symbol_cap=750000; model=None; status="round_budget_exhausted"
    def ask(word):
        nonlocal queries,symbols
        word=tuple(word)
        if word in cache:return cache[word]
        if queries>=cap or symbols+len(word)>symbol_cap: raise RuntimeError("budget")
        target.reset(); out=tuple(target.step(a) for a in word); queries+=1; symbols+=len(word)
        for n in range(len(word)+1):
            p,v=word[:n],out[:n]
            if p in cache and cache[p]!=v: raise ValueError("observed non-determinism")
            cache[p]=v
        return out
    try:
        for round_no in range(8):
            rows={p:tuple(ask(p+s)[len(p):] for s in order(suffixes)) for p in order(prefixes)}; known=set(rows.values()); added=[]
            for p in order(prefixes):
                for a in alphabet:
                    child=p+(a,); child_row=tuple(ask(child+s)[len(child):] for s in order(suffixes))
                    if child not in prefixes and child_row not in known: prefixes.add(child); added.append(child)
            if added: events.append({"type":"successor_row_closure","round":round_no,"added":len(added)}); continue
            if max(map(len,suffixes))<4:
                new=sorted({(a,)+s for a in alphabet for s in suffixes if len(s)<4}-suffixes,key=lambda w:(len(w),w)); suffixes.update(new); events.append({"type":"systematic_suffix_expansion","round":round_no,"added":len(new)}); continue
            rows={p:tuple(ask(p+s)[len(p):] for s in order(suffixes)) for p in order(prefixes)}; reps={}
            for p,row in rows.items(): reps.setdefault(row,p)
            ids={row:i for i,row in enumerate(reps)}; transitions=[]
            for p in reps.values():
                row=[]
                for a in alphabet:
                    child=p+(a,); child_row=tuple(ask(child+s)[len(child):] for s in order(suffixes))
                    if child_row not in ids: raise AssertionError("successor row not closed")
                    row.append((ids[child_row],ask(child)[-1]))
                transitions.append(tuple(row))
            model=Model(alphabet,tuple(transitions)).to_dict(); status="provisional_no_counterexample_after_full_suffix_expansion"; break
    except RuntimeError: status="query_or_symbol_budget_exhausted"
    out={"schema":"kairo.g1.fresh.full_suffix_refinement.v1","case":"G1_FRESH_BOTH_BRANCHES","status":status,"queries":queries,"input_symbols":symbols,"query_budget":cap,"symbol_budget":symbol_cap,"prefixes":len(prefixes),"suffixes":len(suffixes),"max_suffix_length":max(map(len,suffixes)),"learner_states":len(model["transitions"]) if model else None,"model":model,"events":events,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"learner_source_sha256":hashlib.sha256((ROOT/"g1_fresh_current_learner.py").read_bytes()).hexdigest(),"protocol_sha256":hashlib.sha256((ROOT/"G1_FRESH_FULL_SUFFIX_PROTOCOL.md").read_bytes()).hexdigest(),"promotion_authorized":False,"finding":"Systematic all-action suffix expansion diagnostic; acquisition consumes no oracle model or private truth."}
    (ROOT/"verification/AUDIT_G1_FRESH_FULL_SUFFIX.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("status","queries","input_symbols","prefixes","suffixes","max_suffix_length","learner_states","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
