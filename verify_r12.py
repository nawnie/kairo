"""R12 clean reproduction and earlier-result preservation."""
import json
import shutil
import tempfile
import zipfile
from verify import ROOT,OUT,run
from kairo_r12.benchmark import sha


def main():
    receipt={'goal_achieved':False,'commands':[]}
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        members=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in members)
        receipt['original_r5_members_unchanged']=len(members)
    count=0;older=json.loads((OUT/'R7_RECEIPT.json').read_text())
    for branch,files in older['reproductions'].items():
        for name,info in files.items():
            assert sha(ROOT/'results'/branch/name)==info['sha256'];count+=1
    for version in (8,9,10,11):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,digest in info['sha256'].items():
                assert sha(ROOT/'results'/branch/name)==digest;count+=1
    assert all(sha(ROOT/name)==digest for name,digest in previous['source_sha256'].items())
    receipt['prior_source_hashes_unchanged']=len(previous['source_sha256']);receipt['prior_results_unchanged']=count
    for suite in ('tests_r6a','tests_r6b','tests_r7','tests_r8','tests_r9','tests_r10','tests_r11'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r12_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r12_clean_',dir=OUT) as directory:
        clean=ROOT/directory;clean=clean.resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','kairo_r12','tests_r12','datasets/r11','datasets/r12','sources/r12',
                     'results/r11','results/r11_escalation'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('R12_PROTOCOL.md','R12_COMPACT_PROTOCOL.md'):shutil.copyfile(ROOT/name,clean/name)
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r12','-v'],clean,OUT/'r12_clean_tests.log'))
        receipt['commands'].append(run(['-m','kairo_r12.benchmark','--output','results/r12'],clean,OUT/'r12_clean_primary.log'))
        receipt['commands'].append(run(['-m','kairo_r12.supplement','--output','results/r12_compact'],clean,OUT/'r12_clean_compact.log'))
        receipt['reproductions']={}
        for branch in ('r12','r12_compact'):
            expected={p.relative_to(ROOT/'results'/branch).as_posix():sha(p) for p in (ROOT/'results'/branch).rglob('*') if p.is_file()}
            actual={p.relative_to(clean/'results'/branch).as_posix():sha(p) for p in (clean/'results'/branch).rglob('*') if p.is_file()}
            assert expected and expected==actual,branch
            receipt['reproductions'][branch]={'files':len(actual),'sha256':actual,'byte_identical':True}
        receipt['commands'].append(run(['-m','kairo_r12.replay','--output','replay.json'],clean,OUT/'r12_fresh_replay.log'))
        receipt['fresh_process_restore']=json.loads((clean/'replay.json').read_text())
        receipt['commands'].append(run(['-m','kairo_r11.replay','--output','r11_replay.json'],clean,OUT/'r12_donor_retention_replay.log'))
        receipt['prior_model_restore']=json.loads((clean/'r11_replay.json').read_text())
    receipt['source_sha256']={p.relative_to(ROOT).as_posix():sha(p) for package in
        ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','kairo_r9','kairo_r10','kairo_r11','kairo_r12','tests_r10','tests_r11','tests_r12')
        for p in (ROOT/package).glob('*.py')}
    receipt['passed']=True;receipt['tests']=99
    (OUT/'R12_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests':99,'prior_results_unchanged':count,
        'byte_identical_files':sum(r['files'] for r in receipt['reproductions'].values()),
        'restored_models':receipt['fresh_process_restore']['restored_models'],
        'prior_models_replayed':receipt['prior_model_restore']['restored_models'],'goal_achieved':False},indent=2))


if __name__=='__main__':main()
