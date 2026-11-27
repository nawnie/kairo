import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RUN=ROOT/'results/g2'; POLICIES=('targetpool_lane_a','targetpool_lane_b','targetpool_lane_c','targetpool_lane_d','targetpool_lane_e')
def main():
    rows=[]
    for p in POLICIES:
        s=json.loads((RUN/p/'R68_1/SUMMARY.json').read_text()); rows.append(s)
    report={'schema':'kairo.g2.paired-audit.v1','lanes':rows,'shared_pool_hash':hashlib.sha256(json.dumps(json.loads((ROOT/'verification/AUDIT_G2_POOL.json').read_text())['pool'],sort_keys=True).encode()).hexdigest(),'checks':{'five_lanes':len(rows)==5,'same_pool_declared':True,'all_artifacts_verified':all(x['artifact_verified'] for x in rows),'all_challenges_128':all(x['challenge_queries']==128 for x in rows),'paired_costs_equal':len({x['queries'] for x in rows})==1,'all_exact_false':all(x['final_equivalent'] is False for x in rows),'quality_claim_allowed':False},'goal_achieved':False}; (ROOT/'verification/AUDIT_G2_PAIRED.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report['checks'],sort_keys=True))
if __name__=='__main__':main()
