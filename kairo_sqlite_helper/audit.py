from __future__ import annotations
import json
import sqlite3
from pathlib import Path
from .experiment import ROOT,run
def main():
    report=run(); reopened=0
    for policy in report['policies'].values():
        for raw_path in policy['artifact_paths']:
            connection=sqlite3.connect(raw_path); integrity=connection.execute('pragma integrity_check').fetchone()[0]
            assert integrity == 'ok'; connection.execute('select count(*) from inventory').fetchone(); connection.close(); reopened += 1
    report['artifact_reopened_and_verified']=True; report['independent_reopen_count']=reopened
    out=ROOT/'verification'/'SQLITE_HELPER_AUDIT.json'; out.write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,indent=2,sort_keys=True))
if __name__=='__main__': main()
