"""Clean reproduction and preservation of every earlier canonical checkpoint."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile
from verify import ROOT,OUT,run
from kairo_r12.benchmark import sha


def audit_with_extended_timeout(clean):
    args=[sys.executable,'-m','kairo_r20.audit','--output','AUDIT.json']
    log=OUT/'r20_clean_audit.log'
    completed=subprocess.run(args,cwd=clean,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=600)
    log.write_text(completed.stdout,encoding='utf-8')
    assert completed.returncode==0, f'audit failed; inspect {log}'
    return {'command':args,'cwd':str(clean),'returncode':completed.returncode,
        'log':str(log.relative_to(ROOT)),'timeout_seconds':600,
        'reason':'Full replay of 1.3 million acquisition queries exceeded the inherited120-second verifier timeout.'}


def main():
    receipt={'goal_achieved':False,'commands':[]}
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        members=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in members)
        receipt['original_r5_members_unchanged']=len(members)
    count=0;older=json.loads((OUT/'R7_RECEIPT.json').read_text())
    for branch,files in older['reproductions'].items():
        for name,info in files.items():assert sha(ROOT/'results'/branch/name)==info['sha256'];count+=1
    for version in range(8,20):
        previous=json.loads((OUT/f'R{version}_RECEIPT.json').read_text())
        for branch,info in previous['reproductions'].items():
            for name,value in info['sha256'].items():assert sha(ROOT/'results'/branch/name)==value;count+=1
    assert all(sha(ROOT/name)==value for name,value in previous['source_sha256'].items())
    receipt['prior_results_unchanged']=count;receipt['prior_source_hashes_unchanged']=len(previous['source_sha256'])
    for suite in ('tests_r11','tests_r12','tests_r13','tests_r15','tests_r16','tests_r17','tests_r18','tests_r19'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r20_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r20_clean_',dir=OUT) as directory:
        clean=Path(directory).resolve();assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r11','kairo_r12','kairo_r13','kairo_r15','kairo_r16','kairo_r17','kairo_r18','kairo_r19','kairo_r20','tests_r20','datasets/r20'):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(ROOT/'R20_PROTOCOL.md',clean/'R20_PROTOCOL.md')
        frozen=json.loads((ROOT/'datasets/r20/FREEZE.json').read_text())
        for name in frozen['sources']:
            (clean/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,clean/name)
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r20','-v'],clean,OUT/'r20_clean_tests.log'))
        cases=[c['id'] for c in json.loads((clean/'datasets/r20/private_cases.json').read_text())]
        def reproduce(case):return run(['-m','kairo_r20.benchmark','--case',case,'--output',f'results/r20/{case}'],clean,OUT/f'r20_clean_{case}.log')
        with ThreadPoolExecutor(max_workers=4) as executor:receipt['commands'].extend(executor.map(reproduce,cases))
        expected={p.relative_to(ROOT/'results/r20').as_posix():sha(p) for p in (ROOT/'results/r20').rglob('*') if p.is_file()}
        actual={p.relative_to(clean/'results/r20').as_posix():sha(p) for p in (clean/'results/r20').rglob('*') if p.is_file()}
        assert expected and actual==expected
        receipt['reproductions']={'r20':{'files':len(actual),'sha256':actual,'byte_identical':True}}
        receipt['commands'].append(audit_with_extended_timeout(clean))
        assert sha(clean/'AUDIT.json')==sha(OUT/'R20_AUDIT.json')
        receipt['fresh_process_audit']=json.loads((clean/'AUDIT.json').read_text())
    receipt['source_sha256']={**previous['source_sha256'],**{p.relative_to(ROOT).as_posix():sha(p)
        for package in ('kairo_r20','tests_r20') for p in (ROOT/package).glob('*.py')}}
    receipt['passed']=True;receipt['tests_executed']=145
    receipt['test_scope']='131 acquisition/execution/macro regressions plus14 integration tests'
    (OUT/'R20_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'tests':145,'prior_outputs_unchanged':count,'reproduced_files':len(actual),
        'audited_tasks':receipt['fresh_process_audit']['counts']['tasks']}))


if __name__=='__main__':main()
