"""Create an additive, checksummed delivery; keep local pilot work outside it."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'delivery'
OUT.mkdir(exist_ok=True)
for receipt in ('RECEIPT.json', 'R6B_RECEIPT.json', 'EXPLORER_CHECK.json'):
    assert json.loads((ROOT / 'verification' / receipt).read_text())['passed'], receipt

files = []
for path in sorted(ROOT.rglob('*')):
    if not path.is_file():
        continue
    rel = path.relative_to(ROOT)
    if any(part in ('delivery', '__pycache__', '.git') or part.startswith('r6b_clean_')
           or part.startswith('r6a_clean_') for part in rel.parts):
        continue
    if path.name in ('GROWING_PILOT.json', 'explorer-script.js'):
        continue
    files.append((path, rel.as_posix()))
manifest = {name: {'bytes': path.stat().st_size,
                   'sha256': hashlib.sha256(path.read_bytes()).hexdigest()} for path, name in files}
destination = OUT / 'Kairo_Discovery_Lab_R6b_Compositional_Growth_2026-09-07.zip'
with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as archive:
    for path, name in files:
        archive.write(path, 'Kairo/' + name)
    archive.writestr('Kairo/BUNDLE_MANIFEST.json', json.dumps(manifest, indent=2) + '\n')
with zipfile.ZipFile(destination) as archive:
    assert archive.testzip() is None
    for name, info in manifest.items():
        assert hashlib.sha256(archive.read('Kairo/' + name)).hexdigest() == info['sha256']
report = OUT / 'Kairo_R6b_Compositional_Growth_RUN_REPORT_2026-09-07.md'
shutil.copyfile(ROOT / 'R6B_REPORT.md', report)
replay = OUT / 'Kairo_R6b_Evidence_Replay_2026-09-07.html'
shutil.copyfile(ROOT / 'KAIRO_EXPLORER.html', replay)
receipt = {'files_in_bundle': len(files), 'zip_integrity_verified': True,
           'artifacts': [{'path': str(p), 'bytes': p.stat().st_size,
                          'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                         for p in (destination, report, replay)]}
(OUT / 'DELIVERY_RECEIPT.json').write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt, indent=2))
