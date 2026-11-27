import json
from pathlib import Path
from .reservoir_experiment import OUT, run
def main():
    expected=[run(k,s,d) for d in (7,11) for k in ('delayed','parity','reversal') for s in (11,17,23,29,31)]
    actual=json.loads((OUT/'SUMMARY.json').read_text())['rows']
    stable_fields=('kind','seed','delay','base_mae','fixed_window_mae','reservoir_mae','reload_exact','parameters','samples')
    stable=lambda row: tuple(row[k] for k in stable_fields)
    ok=all(stable(a)==stable(e) for a,e in zip(actual,expected)) and all(x['reload_exact'] for x in actual)
    report={'rows':len(actual),'independent_recomputed':True,'deterministic_fields_stable':ok,'timing_is_volatile_receipt_only':True,'reload_exact':all(x['reload_exact'] for x in actual),'promotion_cases':sum(x['reservoir_mae']<x['fixed_window_mae'] for x in actual),'promote':ok and sum(x['reservoir_mae']<x['fixed_window_mae'] for x in actual)>=15}
    (OUT/'AUDIT.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report))
if __name__=='__main__': main()
