import hashlib,json
from pathlib import Path
from kairo_n0.n1_experiment import run,TRAINING_EPOCHS
ROOT=Path(__file__).resolve().parent
def main():
    result=run(); protocol=ROOT/"N1_CURRENT_12_EPOCH_PROTOCOL.md"; source=ROOT/"kairo_n0"/"n1_experiment.py"
    out={"schema":"kairo.n1.current.12_epoch.audit.v1","training_epochs":TRAINING_EPOCHS,"result":result,"structured_exceeds_raw":result["structured_accuracy"]>result["raw_accuracy"],"structured_exceeds_random":result["structured_accuracy"]>result["random_accuracy_mean"],"evaluator_truth_in_training":result["evaluator_truth_in_training"],"kairo_promotion":result["kairo_promotion"],"source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),"protocol_sha256":hashlib.sha256(protocol.read_bytes()).hexdigest(),"prior_8_epoch_result_preserved":True,"promotion_authorized":False,"finding":"Current corrected-source N1 12-epoch candidate; the prior 8-epoch tie and historical clean-HEAD result remain preserved separately."}
    (ROOT/"verification/AUDIT_N1_CURRENT_12_EPOCH.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"training_epochs":TRAINING_EPOCHS,"raw_accuracy":result["raw_accuracy"],"structured_accuracy":result["structured_accuracy"],"structured_exceeds_raw":out["structured_exceeds_raw"],"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
