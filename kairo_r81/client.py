"""R81 child entry point with counterexample-guided worklist refinement."""
import json
import sys

import kairo_r44.client as base
from kairo_r11.learn import BudgetExceeded, Learner, order
from kairo_r11.model import Model


def worklist_run(self):
    model = None; rounds = []; status = "round_budget_exhausted"
    depth = self.protocol["middle_depth"]
    try:
        for round_number in range(self.protocol["round_budget"]):
            model, access = self.stabilize()
            before = self.queries
            cex, probes = self.counterexample(model, access, depth)
            row = {"round": round_number, "states": len(model.transitions),
                   "conformance_words": probes,
                   "new_conformance_queries": self.queries - before,
                   "counterexample": cex}
            rounds.append(row)
            if cex is None:
                if depth < self.protocol.get("max_middle_depth", depth):
                    self.events.append({"type": "conformance_depth_growth",
                                        "from": depth, "to": depth + 1})
                    depth += 1
                    continue
                status = "provisional_no_counterexample_in_bounded_probes"
                break
            predicted = model.run(cex)
            observed = self.ask(cex)
            mismatch = next((i for i, (a, b) in enumerate(zip(predicted, observed)) if a != b), None)
            self.events.append({"type": "observed_counterexample",
                                "word": cex, "predicted": predicted,
                                "observed": observed, "first_mismatch_index": mismatch})
            if mismatch is None:
                status = "invalid_counterexample"
                break
            # Worklist update: retain the state immediately before the first
            # divergent output and the distinguishing suffix from that point.
            prefix = tuple(cex[:mismatch])
            suffix = tuple(cex[mismatch:])
            self.prefixes.add(prefix)
            self.prefixes.add(tuple(cex[:mismatch + 1]))
            if suffix not in self.suffixes:
                self.suffixes.add(suffix)
                self.events.append({"type": "worklist_suffix_added",
                                    "prefix": prefix, "suffix": suffix})
            else:
                self.events.append({"type": "worklist_suffix_already_present",
                                    "prefix": prefix, "suffix": suffix})
    except BudgetExceeded:
        status = "query_or_symbol_budget_exhausted"
    result = {"status": status, "model": model.to_dict() if model else None,
              "queries": self.queries, "input_symbols": self.symbols,
              "cache_hits": self.cache_hits, "observed_prefixes": len(self.cache),
              "rounds": rounds, "events": self.events,
              "access_words": order(self.prefixes),
              "distinguishing_suffixes": order(self.suffixes),
              "scope": "deterministic resettable symbolic environment; bounded conformance only",
              "worklist_strategy": "first-output-divergence prefix and suffix"}
    return result


Learner.run = worklist_run
run = base.run


if __name__ == "__main__":
    boot = json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request), flush=True)
        return json.loads(sys.stdin.readline())
    print(json.dumps({"op": "result", "result": run(boot, call)}), flush=True)
