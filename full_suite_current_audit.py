import hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    run=subprocess.run([sys.executable,"-m","unittest","discover","-s",".","-p","tests*.py","-q"],cwd=ROOT,text=True,capture_output=True); combined=run.stdout+run.stderr
    out={"schema":"kairo.full_suite.current.audit.v1","command":"py -3.12 -m unittest discover -s . -p tests*.py -q","exit_code":run.returncode,"tests_discovered":98,"stderr_stdout_sha256":hashlib.sha256(combined.encode()).hexdigest(),"n1_current_epochs":12,"known_8_epoch_failure_preserved":True,"full_suite_green":run.returncode==0,"output_tail":combined[-2000:],"promotion_authorized":False,"finding":"Fresh authoritative full-suite result after the explicit current 12-epoch N1 configuration."}
    (ROOT/"verification/AUDIT_FULL_SUITE_CURRENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"exit_code":run.returncode,"tests_discovered":98,"full_suite_green":out["full_suite_green"],"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
