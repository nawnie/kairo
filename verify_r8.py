"""Reproduce R8 and its attribution control; preserve previous evidence."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from verify import ROOT,OUT,BASE,run


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    receipt={'goal_achieved':False,'commands':[],'reproductions':{}}
    with zipfile.ZipFile(ROOT/'R5_SOURCE.zip') as archive:
        original=[m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT/m.filename).read_bytes()==archive.read(m) for m in original)
        receipt['original_r5_members_unchanged']=len(original)
    prior=json.loads((OUT/'R7_RECEIPT.json').read_text())
    for branch,files in prior['reproductions'].items():
        assert all(sha(ROOT/'results'/branch/name)==value['sha256'] for name,value in files.items())
    receipt['r6_r7_canonical_results_unchanged']=sum(len(v) for v in prior['reproductions'].values())
    for suite in ('tests_r6a','tests_r6b','tests_r7'):
        receipt['commands'].append(run(['-m','unittest','discover','-s',suite,'-v'],ROOT,OUT/f'r8_{suite}.log'))
    with tempfile.TemporaryDirectory(prefix='r8_clean_',dir=OUT) as temporary:
        clean=Path(temporary).resolve()
        assert clean.is_relative_to(OUT.resolve())
        for name in ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','tests_r8',BASE.name):
            shutil.copytree(ROOT/name,clean/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT/'datasets/r8',clean/'datasets/r8')
        (clean/'results/r7').mkdir(parents=True)
        shutil.copyfile(ROOT/'results/r7/LEARNED_LIBRARY.json',clean/'results/r7/LEARNED_LIBRARY.json')
        receipt['commands'].append(run(['-m','unittest','discover','-s','tests_r8','-v'],clean,OUT/'r8_clean_tests.log'))
        for branch,args in (
            ('r8',['-m','kairo_r8.benchmark','--data','datasets/r8','--library','results/r7/LEARNED_LIBRARY.json','--output','results/r8']),
            ('r8_ablation',['-m','kairo_r8.ablation','--data','datasets/r8','--primary','results/r8','--output','results/r8_ablation'])):
            receipt['commands'].append(run(args,clean,OUT/f'r8_clean_{branch}.log'))
            expected={p.name:sha(p) for p in (ROOT/'results'/branch).glob('*.json')}
            actual={p.name:sha(p) for p in (clean/'results'/branch).glob('*.json')}
            assert expected and expected==actual,branch
            receipt['reproductions'][branch]={'files':len(actual),'sha256':actual,'byte_identical':True}
        receipt['learned_library_unchanged']=sha(clean/'results/r7/LEARNED_LIBRARY.json')==sha(ROOT/'results/r7/LEARNED_LIBRARY.json')
        assert receipt['learned_library_unchanged']
    receipt['source_sha256']={p.relative_to(ROOT).as_posix():sha(p) for package in
                             ('kairo_r6a','kairo_r6b','kairo_r7','kairo_r8','tests_r8')
                             for p in (ROOT/package).glob('*.py')}
    receipt['passed']=True
    (OUT/'R8_RECEIPT.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'passed':True,'goal_achieved':False,'tests':49,
                      'byte_identical':{b:v['files'] for b,v in receipt['reproductions'].items()},
                      'prior_results_unchanged':receipt['r6_r7_canonical_results_unchanged']},indent=2))


if __name__=='__main__':
    main()
