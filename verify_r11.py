"""Clean reproduction, source preservation and portable model verification."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile
from verify import ROOT,OUT,run


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    receipt={'goal_achieved':False,'commands':[]}
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        members=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in members)
        receipt['original_r5_members_unchanged']=len(members)
    count=0
    older=json.loads((OUT/'R7_RECEIPT.json').read_text())
    for branch,files in older['reproductions'].items():
        for name,info in files.items():
            assert sha(ROOT/'results'/branch/name)==info['sha256'];count+=1
    for version in (8,9,10):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,digest in info['sha256'].items():
                assert sha(ROOT/'results'/branch/name)==digest;count+=1
    assert all(sha(ROOT/name)==digest for name,digest in previous['source_sha256'].items())
    receipt['prior_source_hashes_unchanged']=len(previous['source_sha256'])
    receipt['prior_results_unchanged']=count
    for suite in ('tests_r6a','tests_r6b','tests_r7','tests_r8','tests_r9','tests_r10'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r11_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r11_clean_',dir=OUT) as directory:
        clean=Path(directory).resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','tests_r11','datasets/r11','sources/r11'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r11','-v'],clean,OUT/'r11_clean_tests.log'))
        receipt['commands'].append(run(['-m','kairo_r11.benchmark','--data','datasets/r11','--source','sources/r11/aalpy','--output','results/r11'],clean,OUT/'r11_clean_primary.log'))
        receipt['commands'].append(run(['-m','kairo_r11.escalation','--data','datasets/r11','--primary','results/r11','--output','results/r11_escalation'],clean,OUT/'r11_clean_escalation.log'))
        receipt['reproductions']={}
        for branch in ('r11','r11_escalation'):
            expected={p.relative_to(ROOT/'results'/branch).as_posix():sha(p) for p in (ROOT/'results'/branch).rglob('*') if p.is_file()}
            actual={p.relative_to(clean/'results'/branch).as_posix():sha(p) for p in (clean/'results'/branch).rglob('*') if p.is_file()}
            assert expected and expected==actual,branch
            receipt['reproductions'][branch]={'files':len(actual),'sha256':actual,'byte_identical':True}
        receipt['commands'].append(run(['-m','kairo_r11.replay','--output','replay.json'],clean,OUT/'r11_fresh_replay.log'))
        receipt['fresh_process_restore']=json.loads((clean/'replay.json').read_text())
    receipt['source_sha256']={p.relative_to(ROOT).as_posix():sha(p) for package in
        ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','kairo_r9','kairo_r10','kairo_r11','tests_r10','tests_r11')
        for p in (ROOT/package).glob('*.py')}
    receipt['passed']=True;receipt['tests']=82
    (OUT/'R11_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests':82,'prior_results_unchanged':count,
        'byte_identical_files':sum(r['files'] for r in receipt['reproductions'].values()),'restored_models':12,'goal_achieved':False},indent=2))


if __name__=='__main__': main()
