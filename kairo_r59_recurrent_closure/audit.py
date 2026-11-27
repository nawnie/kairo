import json
from pathlib import Path
from .experiment import run

STABLE=('config','seed','base_mae','fixed_window_mae','reservoir_mae','reload_exact','parameters','samples')
def main():
    root=Path(__file__).resolve().parents[1]/'results'/'r59_recurrent_closure'
    recorded=json.loads((root/'R59_RUN.json').read_text())
    fresh=run()
    stable=all(tuple(a[k] for k in STABLE)==tuple(b[k] for k in STABLE) for a,b in zip(recorded['rows'],fresh['rows']))
    private=all(r['config'] not in ('r57','r58') for r in recorded['rows'])
    result={'rows':len(recorded['rows']),'stable_recomputed':stable,'private_target_audit':private,'reload_exact':recorded['reload_exact'],'resource_receipts':all(r['peak_rss_bytes']>0 and r['peak_python_bytes']>0 and r['elapsed_seconds']>=0 for r in recorded['rows']),'gate_passed':recorded['reservoir_wins_fixed']>=recorded['gate'],'decision':'implement' if stable and private and recorded['reservoir_wins_fixed']>=recorded['gate'] else 'defer'}
    (root/'R59_AUDIT.json').write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result,sort_keys=True))
if __name__=='__main__': main()
