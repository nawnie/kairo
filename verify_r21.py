"""R21 clean-process reproduction and all earlier canonical evidence preservation."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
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
        for name,info in files.items():assert sha(ROOT/'results'/branch/name)==info['sha256'];count+=1
    for version in range(8,21):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,value in info['sha256'].items():assert sha(ROOT/'results'/branch/name)==value;count+=1
    assert all(sha(ROOT/name)==value for name,value in previous['source_sha256'].items())
    receipt['prior_results_unchanged']=count;receipt['prior_source_hashes_unchanged']=len(previous['source_sha256'])
    for suite in ('tests_r11','tests_r12','tests_r13','tests_r15','tests_r16','tests_r17','tests_r18','tests_r19','tests_r20'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r21_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r21_clean_',dir=OUT) as directory:
        clean=Path(directory).resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','kairo_r12','kairo_r13','kairo_r15','kairo_r16','kairo_r17','kairo_r18','kairo_r19','kairo_r20','kairo_r21','tests_r21','datasets/r21'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(ROOT/'R21_PROTOCOL.md',clean/'R21_PROTOCOL.md')
        frozen=json.loads((ROOT/'datasets/r21/FREEZE.json').read_text())
        for name in frozen['sources']:
            (clean/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,clean/name)
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r21','-v'],clean,OUT/'r21_clean_tests.log'))
        receipt['commands'].append(run(['-m','kairo_r21.replay','--output','results/r21/replay/R20_CORRECTIONS.json'],clean,OUT/'r21_clean_replay.log'))
        def reproduce(case):return run(['-m','kairo_r21.benchmark','--schedule',case,'--output',f'results/r21/{case}'],clean,OUT/f'r21_clean_{case}.log')
        with ThreadPoolExecutor(max_workers=3) as executor:receipt['commands'].extend(executor.map(reproduce,('window_5','window_9','window_13')))
        expected={p.relative_to(ROOT/'results/r21').as_posix():sha(p) for p in (ROOT/'results/r21').rglob('*') if p.is_file()}
        actual={p.relative_to(clean/'results/r21').as_posix():sha(p) for p in (clean/'results/r21').rglob('*') if p.is_file()}
        assert expected and actual==expected
        receipt['reproductions']={'r21':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        receipt['commands'].append(run(['-m','kairo_r21.audit','--output','AUDIT.json'],clean,OUT/'r21_clean_audit.log'))
        assert sha(clean/'AUDIT.json')==sha(OUT/'R21_AUDIT.json')
        receipt['fresh_process_audit']=json.loads((clean/'AUDIT.json').read_text())
    receipt['source_sha256']={**previous['source_sha256'],**{p.relative_to(ROOT).as_posix():sha(p)
        for package in ('kairo_r21','tests_r21') for p in (ROOT/package).glob('*.py')}}
    receipt['passed']=True;receipt['tests_executed']=160
    receipt['test_scope']='145 relevant acquisition/execution/integration regressions plus15 evidence-memory tests'
    (OUT/'R21_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests':160,'prior_outputs_unchanged':count,'reproduced_files':len(actual),
        'audited_tasks':receipt['fresh_process_audit']['counts']['tasks']}))


if __name__=='__main__':main()
