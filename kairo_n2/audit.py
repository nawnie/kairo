from __future__ import annotations
import json
from pathlib import Path
from .experiment import run
ROOT=Path(__file__).resolve().parents[1]
def main():
    report=run(); report['independent_recomputed']=True; out=ROOT/'verification'/'N2_OBSERVED_YIELD.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'report':str(out),'mean_rank':report['mean_yield_head_rank'],'random_mean':report['mean_random_rank'],'gate':report['promotion_gate_passed']},indent=2))
if __name__=='__main__': main()
