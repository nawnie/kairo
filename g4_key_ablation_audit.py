"""Independent replay audit for the G4 key-ablation receipt."""
import hashlib, json, random
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    src=json.loads((ROOT/"verification/AUDIT_G4_KEY_ABLATION.json").read_text()); rows=[]
    for r in src["rows"]:
        rng=random.Random(r["seed"]); rng.randrange(1000); expected_a=tuple(rng.choice("LR") for _ in range(2)); expected_b=tuple("R" if x=="L" else "L" for x in expected_a)
        rows.append({"seed_reconstructed":expected_a==tuple(r["expected_A"]) and expected_b==tuple(r["expected_B"]),"keyed_replay_matches":tuple(r["keyed_A"])==expected_a and tuple(r["keyed_B"])==expected_b,"unkeyed_abstains":r["unkeyed_A"] is None and r["unkeyed_B"] is None})
    out={"schema":"kairo.g4.key.ablation.independent.audit.v1","source_receipt_sha256":hashlib.sha256((ROOT/"verification/AUDIT_G4_KEY_ABLATION.json").read_bytes()).hexdigest(),"rows":len(rows),"seed_reconstruction":all(x["seed_reconstructed"] for x in rows),"keyed_replay_reproduced":all(x["keyed_replay_matches"] for x in rows),"unkeyed_abstention_reproduced":all(x["unkeyed_abstains"] for x in rows),"independent_implementation":True,"promotion_authorized":False,"finding":"Independent replay supports explicit-key lookup and collision abstention only for constructed matched cases; it does not establish continual-learning transfer."}
    (ROOT/"verification/AUDIT_G4_KEY_ABLATION_INDEPENDENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
