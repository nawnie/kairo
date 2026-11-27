"""R83 child entry point with collision-directed tail refinement."""
import json
import sys
import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded, Learner, order


def worklist_run(self):
    model = None; rounds = []; status = "round_budget_exhausted"
    depth = self.protocol["middle_depth"]
    try:
        for round_number in range(self.protocol["round_budget"]):
            model, access = self.stabilize(); before = self.queries
            cex, probes = self.counterexample(model, access, depth)
            rounds.append({"round":round_number,"states":len(model.transitions),
                           "conformance_words":probes,
                           "new_conformance_queries":self.queries-before,
                           "counterexample":cex})
            if cex is None:
                if depth < self.protocol.get("max_middle_depth", depth):
                    depth += 1; self.events.append({"type":"conformance_depth_growth","to":depth}); continue
                status = "provisional_no_counterexample_in_bounded_probes"; break
            predicted = model.run(cex); observed = self.ask(cex)
            mismatch = next((i for i,(a,b) in enumerate(zip(predicted,observed)) if a != b), None)
            if mismatch is None: status = "invalid_counterexample"; break
            self.events.append({"type":"observed_counterexample","word":cex,
                                "predicted":predicted,"observed":observed,
                                "first_mismatch_index":mismatch})
            # Add several short tails ending at the first divergence. This
            # creates a local signature for the unresolved successor pair
            # without adding all prefixes or an unbounded suffix table.
            added = []
            for start in range(max(0, mismatch - 3), mismatch + 1):
                prefix = tuple(cex[:start]); suffix = tuple(cex[start:])
                self.prefixes.add(prefix); self.prefixes.add(tuple(cex[:start + 1]))
                if suffix not in self.suffixes:
                    self.suffixes.add(suffix); added.append(suffix)
            self.events.append({"type":"tail_signature_refinement","prefix_end":mismatch,
                                "added_suffixes":added})
    except BudgetExceeded:
        status = "query_or_symbol_budget_exhausted"
    return {"status":status,"model":model.to_dict() if model else None,
            "queries":self.queries,"input_symbols":self.symbols,
            "cache_hits":self.cache_hits,"observed_prefixes":len(self.cache),
            "rounds":rounds,"events":self.events,"access_words":order(self.prefixes),
            "distinguishing_suffixes":order(self.suffixes),
            "scope":"deterministic resettable symbolic environment; bounded conformance only",
            "worklist_strategy":"collision-directed tails length 1-4"}


Learner.run = worklist_run
run = base.run

if __name__ == "__main__":
    boot = json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request), flush=True); return json.loads(sys.stdin.readline())
    print(json.dumps({"op":"result","result":run(boot,call)}), flush=True)
