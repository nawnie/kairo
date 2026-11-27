"""G1 diagnostic: counterexample-tail suffix refinement, oracle-blind."""
from __future__ import annotations
import hashlib,json
import os
from itertools import product
from pathlib import Path
from kairo_r11.model import Model
from g1_fresh_current_learner import TwoBranch
ROOT=Path(__file__).resolve().parent
class TriBranch:
    def __init__(self,case): self.bindings=case["bindings"]; self.state="root"; self.visits=[]; self.committed=False
    def reset(self): self.state="root"; self.visits=[]; self.committed=False
    def step(self,a):
        op=self.bindings[a]
        if op=="begin": self.state="root"; return "begun"
        if op in ("alpha","beta","gamma") and self.state in ("root","alpha","beta","gamma"):
            if op[0].upper() not in self.visits: self.visits.append(op[0].upper())
            self.state=op; return op+"_visited"
        if op=="combine": self.state="combined" if set(self.visits)=={"A","B","G"} else "combine_rejected"; return self.state
        if op=="commit": self.committed=self.state=="combined"; return "committed" if self.committed else "commit_rejected"
        if op=="inspect": return "all_verified" if set(self.visits)=={"A","B","G"} else "partial"
        if op=="close": self.state="closed"; return "closed"
        return "rejected"
def order(words): return sorted(words,key=lambda w:(len(w),w))
def main():
    tri=bool(os.environ.get("KAIRO_TRIBRANCH")); ops=("begin","alpha","beta","gamma","combine","commit","inspect","close") if tri else ("begin","left","right","fork","merge","commit","inspect","close"); case={"bindings":{f"fresh_{i}":ops[i] for i in range(8)}}; target=(TriBranch if tri else TwoBranch)(case); alphabet=tuple(sorted(case["bindings"])); cache={():()}; prefixes={()}; suffixes={tuple([a]) for a in alphabet}; queries=symbols=0; cap=int(os.environ.get("KAIRO_SUFFIX_QUERY_CAP","25000")); symbol_cap=cap*30; model=None; model_snapshot=None; events=[]; status="round_budget_exhausted"; rng_words=[]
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
        depth=1
        for round_no in range(20):
            rows={p:tuple(ask(p+s)[len(p):] for s in order(suffixes)) for p in order(prefixes)}; known=set(rows.values()); added=[]
            for p in order(prefixes):
                for a in alphabet:
                    child=p+(a,); child_row=tuple(ask(child+s)[len(child):] for s in order(suffixes))
                    if child not in prefixes and child_row not in known: prefixes.add(child); added.append(child)
            if added: events.append({"type":"closure_prefixes","round":round_no,"added":len(added)}); continue
            reps={}
            for p,row in rows.items(): reps.setdefault(row,p)
            ids={row:i for i,row in enumerate(reps)}; transitions=[]
            for p in reps.values():
                row=[]
                for a in alphabet:
                    child=p+(a,); child_row=tuple(ask(child+s)[len(child):] for s in order(suffixes))
                    if child_row not in ids: raise AssertionError("successor row not closed")
                    row.append((ids[child_row],ask(child)[-1]))
                transitions.append(tuple(row))
            model=Model(alphabet,tuple(transitions)); model_snapshot={"queries":queries,"input_symbols":symbols,"prefixes":len(prefixes),"suffixes":len(suffixes),"states":len(model.transitions)}; tested=set(); mismatch=None
            middles=[()] + [w for n in range(1,depth+1) for w in product(alphabet,repeat=n)]
            for p in order(reps.values()):
                for middle in middles:
                    for suffix in order(suffixes):
                        word=p+middle+suffix
                        if word in tested: continue
                        tested.add(word)
                        if ask(word)!=model.run(word): mismatch=word; break
                    if mismatch: break
                if mismatch: break
            if mismatch:
                prefixes.update(mismatch[:n] for n in range(len(mismatch)+1)); tails={mismatch[n:] for n in range(1,len(mismatch))}
                new=tails-suffixes; suffixes.update(new); events.append({"type":"counterexample_tail_refinement","round":round_no,"word":list(mismatch),"new_suffixes":len(new),"probes":len(tested)}); depth=min(depth+1,3); continue
            if depth<3: depth+=1; events.append({"type":"conformance_depth_growth","round":round_no,"to":depth}); continue
            status="provisional_no_counterexample_after_tail_refinement"; break
    except RuntimeError: status="query_or_symbol_budget_exhausted"
    extended=cap>25000; protocol=ROOT/("G1_FRESH_TRIBRANCH_PROTOCOL.md" if tri else ("G1_FRESH_COUNTEREXAMPLE_SUFFIX_EXTENDED_PROTOCOL.md" if extended else "G1_FRESH_COUNTEREXAMPLE_SUFFIX_PROTOCOL.md")); output=ROOT/("verification/AUDIT_G1_FRESH_TRIBRANCH.json" if tri else ("verification/AUDIT_G1_FRESH_COUNTEREXAMPLE_SUFFIX_EXTENDED.json" if extended else "verification/AUDIT_G1_FRESH_COUNTEREXAMPLE_SUFFIX.json"))
    out={"schema":"kairo.g1.fresh.counterexample_suffix.extended.v1" if extended else "kairo.g1.fresh.counterexample_suffix.v2","case":"G1_FRESH_TRIBRANCH" if tri else "G1_FRESH_BOTH_BRANCHES","status":status,"queries":queries,"input_symbols":symbols,"query_budget":cap,"symbol_budget":symbol_cap,"prefixes":len(prefixes),"suffixes":len(suffixes),"model_build_snapshot":model_snapshot,"learner_states":len(model.transitions) if model else None,"model":model.to_dict() if model else None,"events":events,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"learner_source_sha256":hashlib.sha256((ROOT/"g1_fresh_current_learner.py").read_bytes()).hexdigest(),"protocol_sha256":hashlib.sha256(protocol.read_bytes()).hexdigest(),"promotion_authorized":False,"finding":"Counterexample-tail suffix refinement diagnostic; no oracle model or private truth enters acquisition."}
    output.write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("status","queries","input_symbols","prefixes","suffixes","learner_states","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
