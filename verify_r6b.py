"""Verify new composition work without needlessly rerunning unchanged R5/R6a."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from verify import ROOT, OUT, BASE, run


def main():
    previous = json.loads((OUT / 'RECEIPT.json').read_text())
    assert previous['passed'], 'R5/R6a receipt must already pass'
    with zipfile.ZipFile(ROOT / 'R5_SOURCE.zip') as archive:
        files = [m for m in archive.infolist() if not m.is_dir()]
        assert all((ROOT / m.filename).read_bytes() == archive.read(m) for m in files)
    receipt = {'baseline_receipt': 'verification/RECEIPT.json', 'r5_files_unchanged': len(files), 'commands': []}
    receipt['commands'].append(run(['-m', 'unittest', 'discover', '-s', 'tests_r6b', '-v'], ROOT, OUT / 'r6b_tests.log'))
    # Use a fresh output directory to make orphan output files visible, not part
    # of a claimed clean reproduction. Delivery results are copied only by name.
    with tempfile.TemporaryDirectory(prefix='r6b_clean_', dir=OUT) as temp:
        clean = Path(temp)
        for name in ('kairo_r6a', 'kairo_r6b', 'tests_r6b', BASE.name):
            shutil.copytree(ROOT / name, clean / name, ignore=shutil.ignore_patterns('__pycache__'))
        run(['-m', 'unittest', 'discover', '-s', 'tests_r6b', '-v'], clean, OUT / 'r6b_clean_tests.log')
        run(['-m', 'kairo_r6b.benchmark', '--output', 'results'], clean, OUT / 'r6b_clean_run.log')
        hashes = {}
        for path in sorted((clean / 'results').rglob('*.json')):
            relative = path.relative_to(clean / 'results')
            delivery = ROOT / 'results/r6b' / relative
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            actual = hashlib.sha256(delivery.read_bytes()).hexdigest()
            hashes[relative.as_posix()] = {'sha256': actual, 'clean_copy_sha256': expected, 'equal': actual == expected}
        assert all(r['equal'] for r in hashes.values()), 'R6b reproduction mismatch'
        receipt['r6b_clean_reproduction'] = hashes
    receipt['passed'] = True
    (OUT / 'R6B_RECEIPT.json').write_bytes((json.dumps(receipt, indent=2) + '\n').encode())
    print(json.dumps({'passed': True, 'r6b_json_files_byte_identical': len(hashes),
                      'r5_files_unchanged': len(files)}, indent=2))


if __name__ == '__main__':
    main()
