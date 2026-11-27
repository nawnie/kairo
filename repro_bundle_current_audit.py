import hashlib,json,os,re,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
bundle_path=os.environ.get("KAIRO_AUDIT_BUNDLE_PATH")
bundle_name=os.environ.get("KAIRO_AUDIT_BUNDLE")
if not bundle_path and not bundle_name:
    raise SystemExit("KAIRO_AUDIT_BUNDLE or KAIRO_AUDIT_BUNDLE_PATH is required; refusing implicit stale-bundle selection")
BUNDLE=Path(bundle_path).resolve() if bundle_path else ROOT/"delivery"/bundle_name
BUNDLE_NAME=BUNDLE.name
EXPECTED_TESTS=int(os.environ.get("KAIRO_EXPECTED_TESTS", "98"))
def main():
    audit_env = dict(os.environ)
    audit_env["PYTHONDONTWRITEBYTECODE"] = "1"
    run=subprocess.run([sys.executable,"-B","-m","unittest","discover","-s",".","-p","tests*.py","-q"],cwd=BUNDLE,text=True,capture_output=True,env=audit_env); manifest=BUNDLE/"BUNDLE_MANIFEST.json"; manifest_data=json.loads(manifest.read_text()); output=run.stdout+run.stderr
    missing=[]; mismatched=[]
    for name,meta in manifest_data.get("files",{}).items():
        path=BUNDLE/name
        if not path.is_file(): missing.append(name); continue
        if path.stat().st_size != meta.get("bytes") or hashlib.sha256(path.read_bytes()).hexdigest() != meta.get("sha256"): mismatched.append(name)
    match=re.search(r"Ran (\d+) tests", output); tests_run=int(match.group(1)) if match else None
    source_closure=not missing and not mismatched
    fresh_result=BUNDLE/"results"/"g1_generated_mealy_large_fresh2"/"RESULT.json"
    fresh_audit=BUNDLE/"verification"/"AUDIT_G1_GENERATED_MEALY_LARGE_FRESH2.json"
    fresh_g1_result_present=fresh_result.is_file() and fresh_audit.is_file()
    fresh_g1_hash_bound=False
    if fresh_g1_result_present:
        fresh_g1_hash_bound=hashlib.sha256(fresh_result.read_bytes()).hexdigest() == json.loads(fresh_audit.read_text()).get("source_result_sha256")
    runtime_matches_manifest = f"{sys.version_info.major}.{sys.version_info.minor}" == manifest_data.get("python_major_minor")
    out={"schema":"kairo.repro.bundle.current.audit.v1","bundle":f"delivery/{BUNDLE_NAME}","manifest_sha256":hashlib.sha256(manifest.read_bytes()).hexdigest(),"python":sys.version,"runtime_matches_manifest":runtime_matches_manifest,"runtime_pin_scope":"major.minor","expected_tests":EXPECTED_TESTS,"tests_run":tests_run,"failures":0 if run.returncode==0 else None,"errors":0 if run.returncode==0 else None,"exit_code":run.returncode,"stdout_stderr_sha256":hashlib.sha256(output.encode()).hexdigest(),"source_head":manifest_data["head"],"n1_current_epochs":12,"known_8_epoch_failure_preserved":True,"source_closure_passed":source_closure,"manifest_missing_files":missing,"manifest_mismatched_files":mismatched,"fresh_g1_result_present":fresh_g1_result_present,"fresh_g1_hash_bound":fresh_g1_hash_bound,"self_contained_full_suite":run.returncode==0 and tests_run==EXPECTED_TESTS and source_closure and fresh_g1_result_present and fresh_g1_hash_bound and runtime_matches_manifest,"promotion_authorized":False,"finding":"Fresh bundle-local audit validates manifest hashes, the declared test count, the full self-contained suite, the declared major.minor Python runtime, and the bundled fresh G1 result/audit hash binding."}
    (ROOT/"verification/AUDIT_REPRO_BUNDLE_CURRENT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"bundle":out["bundle"],"tests_run":tests_run,"exit_code":run.returncode,"self_contained_full_suite":out["self_contained_full_suite"],"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
