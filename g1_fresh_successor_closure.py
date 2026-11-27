"""Fresh G1 successor-row closure learner; bounded and oracle-blind."""
from __future__ import annotations
import hashlib,json
from pathlib import Path
from kairo_r11.model import Model
from g1_fresh_current_learner import TwoBranch
ROOT=Path(__file__).resolve().parent
def main():
    ops=("begin","left","right","fork","merge","commit","inspect","close"); case={"bindings":{f"fresh_{i}":ops[i] for i in range(8)}}; target=TwoBranch(case); cap=25000; cache={():()}; prefixes={()}; suffixes={tuple([f"fresh_{i}"]) for i in range(8)}; queries=0; events=[]
    symbols=0
    symbol_cap=750000
    def ask(word):
        nonlocal queries,symbols
        word=tuple(word)
        if word in cache:return cache[word]
        if queries>=cap or symbols+len(word)>symbol_cap: raise RuntimeError("budget")
        target.reset(); out=tuple(target.step(a) for a in word); queries+=1
        symbols+=len(word)
        for n in range(len(word)+1):
            prefix,value=word[:n],out[:n]
            if prefix in cache and cache[prefix]!=value: raise ValueError("observed non-determinism")
            cache[prefix]=value
        return out
    status="round_budget_exhausted"; model=None
    try:
        for round_no in range(12):
            rows={p:tuple(ask(p+s)[len(p):] for s in sorted(suffixes,key=lambda x:(len(x),x))) for p in sorted(prefixes,key=lambda x:(len(x),x))}
            known=set(rows.values()); added=[]
            for p in sorted(prefixes,key=lambda x:(len(x),x)):
                for a in sorted(case["bindings"]):
                    child=p+(a,)
                    if child not in prefixes and tuple(ask(child+s)[len(child):] for s in sorted(suffixes,key=lambda x:(len(x),x))) not in known:
                        prefixes.add(child); added.append(child)
            if added: events.append({"type":"successor_row_closure","round":round_no,"added":len(added)}); continue
            split=None
            groups={}
            for p,row in rows.items(): groups.setdefault(row,[]).append(p)
            for group in groups.values():
                if len(group)<2: continue
                for left in group:
                    for right in group:
                        if left>=right: continue
                        for a in sorted(case["bindings"]):
                            for b in sorted(case["bindings"]):
                                lv=ask(left+(a,b))[-1]; rv=ask(right+(a,b))[-1]
                                if lv!=rv: split=(a,b); break
                            if split: break
                        if split: break
                    if split: break
                if split: break
            if split and split not in suffixes: suffixes.add(split); events.append({"type":"successor_distinguishing_suffix","suffix":split,"round":round_no}); continue
            status="provisional_no_counterexample_in_successor_refinement"; break
        if prefixes:
            rows={p:tuple(ask(p+s)[len(p):] for s in sorted(suffixes,key=lambda x:(len(x),x))) for p in sorted(prefixes,key=lambda x:(len(x),x))}; reps={};
            for p,row in rows.items(): reps.setdefault(row,p)
            access=list(reps.values()); ids={row:i for i,row in enumerate(reps)}; transitions=[]
            for p in access:
                row=[]
                for a in sorted(case["bindings"]):
                    child=p+(a,)
                    child_row=tuple(ask(child+s)[len(child):] for s in sorted(suffixes,key=lambda x:(len(x),x)))
                    if child_row not in ids: raise AssertionError("successor row not closed")
                    row.append((ids[child_row],ask(child)[-1]))
                transitions.append(tuple(row))
            model=Model(tuple(sorted(case["bindings"])),tuple(transitions)).to_dict()
    except RuntimeError: status="query_cap_exhausted"
    out={"schema":"kairo.g1.fresh.successor_closure.v3","case":"G1_FRESH_BOTH_BRANCHES","status":status,"queries":queries,"input_symbols":symbols,"query_budget":cap,"symbol_budget":symbol_cap,"cache_entries":len(cache),"prefixes":len(prefixes),"suffixes":len(suffixes),"learner_states":len(model["transitions"]) if model else None,"model":model,"events":events,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"learner_source_sha256":hashlib.sha256((ROOT/"g1_fresh_current_learner.py").read_bytes()).hexdigest(),"protocol_sha256":hashlib.sha256((ROOT/"G1_FRESH_SUCCESSOR_CLOSURE_PROTOCOL.md").read_bytes()).hexdigest(),"promotion_authorized":False,"finding":"Successor-row closure strategy with deterministic prefix consistency and explicit successor-row closure validation; no oracle truth is consumed by acquisition."}; (ROOT/"verification/AUDIT_G1_FRESH_SUCCESSOR_CLOSURE.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("status","queries","input_symbols","prefixes","suffixes","learner_states","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
