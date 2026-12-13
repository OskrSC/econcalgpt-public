"""Verify the curated publication, excluding only Git's internal directory."""
import hashlib
import json
import os
from pathlib import Path


def verify(root):
    root = root.resolve()
    manifest = json.loads((root / 'public-manifest.json').read_text())
    approved = set(json.loads((root / 'ci/approved-inventory.json').read_text()))
    original = json.loads((root / 'ci/rc2-source-manifest.json').read_text())
    if len(original) != 85 or len(approved) != 94 or set(manifest) != approved:
        raise ValueError('Unexpected inventory')
    if any(manifest.get(k) != v for k,v in original.items()):
        raise ValueError('Original RC2 content changed')
    actual = {}
    for directory, dirs, files in os.walk(root, followlinks=False):
        folder = Path(directory)
        if folder == root and '.git' in dirs:
            dirs.remove('.git')
        for name in dirs + files:
            if (folder / name).is_symlink():
                raise ValueError('Symlink not allowed')
        for name in files:
            p = folder / name
            if p == root / 'public-manifest.json':
                continue
            actual[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    if actual != manifest:
        raise ValueError('Unexpected or changed publication files')
    print(json.dumps({'status':'passed','files':len(actual),'original_files':len(original)}))


if __name__ == '__main__':
    verify(Path(__file__).resolve().parents[1])
