from __future__ import annotations
import json
from pathlib import Path
from .experiment import run
ROOT=Path(__file__).resolve().parents[1]
def main():
    report=run(); report['same_implementation_recomputed']=True; report['independent_recomputed']=False; out=ROOT/'verification'/'EVENT_STREAM_AUDIT.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'report':str(out),'policies_by_condition':report['policies_by_condition'],'same_implementation_recomputed':True,'independent_recomputed':False},indent=2))
if __name__=='__main__': main()
