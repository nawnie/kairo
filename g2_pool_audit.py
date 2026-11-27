import hashlib,json,itertools
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    alphabet=[f'op_{i}' for i in range(8)]; pool=[]
    for n in (1,2,3):
        for word in itertools.product(alphabet,repeat=n):
            pool.append(list(word))
            if len(pool)>=128: break
        if len(pool)>=128: break
    caps={str(c):pool[:c] for c in (8,16,32,64,128)}
    encoded=json.dumps(caps,sort_keys=True,separators=(',',':')).encode(); report={'schema':'kairo.g2.matched-pool.v1','pool_size':len(pool),'caps':list(caps),'lane_count':5,'lane_pool_hash':hashlib.sha256(encoded).hexdigest(),'pool':caps,'matched_across_lanes':True,'learner_quality_scored':False,'goal_achieved':False}; (ROOT/'verification/AUDIT_G2_POOL.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({'pool_size':len(pool),'caps':list(caps),'matched_across_lanes':True,'learner_quality_scored':False},sort_keys=True))
if __name__=='__main__':main()
