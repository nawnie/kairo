import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def label(word):
    if len(word)==1:return "new"
    if len(set(word))==1:return "repeat"
    if len(word)==3 and word[0]==word[2]:return "return"
    if len(word)==3 and len(set(word))==3:return "all_new3"
    if len(word)==4 and word[0]==word[3]:return "revisit4"
    if len(word)==4 and len(set(word))==4:return "all_new4"
    return "new"
def main():
    src=json.loads((ROOT/"verification/AUDIT_N1_PREREGISTERED_FOLLOWUP.json").read_text()); checks=[]
    for r in src["rows"]:
        expected=[label(w) for w in r["heldout_words"]]; raw=sum(a==b for a,b in zip(r["raw_predictions"],expected)); structured=sum(a==b for a,b in zip(r["structured_predictions"],expected)); checks.append({"expected_match":expected==r["expected"],"raw_match":raw/len(expected)==r["raw_accuracy"],"structured_match":structured/len(expected)==r["structured_accuracy"],"win_match":(structured>raw)==(r["structured_accuracy"]>r["raw_accuracy"])})
    out={"schema":"kairo.n1.preregistered.followup.audit.v1","source_receipt_sha256":hashlib.sha256((ROOT/"verification/AUDIT_N1_PREREGISTERED_FOLLOWUP.json").read_bytes()).hexdigest(),"rows":len(checks),"expected_reconstructed":all(x["expected_match"] for x in checks),"predictions_replayed":all(x["raw_match"] and x["structured_match"] for x in checks),"wins_replayed":all(x["win_match"] for x in checks),"independent_implementation":True,"promotion_authorized":False,"finding":"Frozen end-to-end optimizer run on fresh history-4 renamings; independent audit replays stored predictions only and does not independently rerun optimization."}
    (ROOT/"verification/AUDIT_N1_PREREGISTERED_FOLLOWUP_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
