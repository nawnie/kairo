"""Create an additive R22 snapshot without overwriting the previous delivery."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'delivery'
OUT.mkdir(exist_ok=True)
receipt = json.loads((ROOT / 'verification/R22_RECEIPT.json').read_text())
assert receipt['passed'] and not receipt['goal_achieved']
files = []
for path in sorted(ROOT.rglob('*')):
    if not path.is_file():
        continue
    rel = path.relative_to(ROOT)
    if any(p in ('delivery', '__pycache__', '.git') or '_clean_' in p
           for p in rel.parts[:-1]):
        continue
    if path.name == 'explorer-script.js':
        continue
    files.append((path, rel.as_posix()))
manifest = {name: {'bytes': p.stat().st_size,
                   'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
            for p, name in files}
destination = OUT / 'Kairo_R22_Negative_Evidence_File_Workflows_2026-09-08.zip'
assert not destination.exists(), 'Do not overwrite an existing delivery'
with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as archive:
    for path, name in files:
        archive.write(path, 'Kairo/' + name)
    archive.writestr('Kairo/BUNDLE_MANIFEST.json', json.dumps(manifest, indent=2) + '\n')
with zipfile.ZipFile(destination) as archive:
    assert archive.testzip() is None
    for name, info in manifest.items():
        data = archive.read('Kairo/' + name)
        assert len(data) == info['bytes']
        assert hashlib.sha256(data).hexdigest() == info['sha256']
report = OUT / 'Kairo_R22_RUN_REPORT_2026-09-08.md'
shutil.copyfile(ROOT / 'R22_REPORT.md', report)
delivery = {'goal_achieved': False, 'files_in_bundle': len(files),
            'zip_integrity_verified': True,
            'artifacts': [{'path': str(p), 'bytes': p.stat().st_size,
                           'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                          for p in (destination, report)]}
(OUT / 'R22_DELIVERY_RECEIPT.json').write_text(json.dumps(delivery, indent=2) + '\n')
print(json.dumps(delivery, indent=2))



