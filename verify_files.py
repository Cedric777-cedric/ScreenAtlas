"""Check the distributed snapshot before running/rebuilding it (stdlib only)."""
from pathlib import Path
import hashlib,json,sys
r=Path(__file__).resolve().parent
m=json.loads((r/'MANIFEST.sha256.json').read_text(encoding='utf8'))
bad=[name for name,digest in m['files'].items() if not (r/name).is_file() or hashlib.sha256((r/name).read_bytes()).hexdigest()!=digest]
print('PASS' if not bad else 'FAIL',len(m['files']),'archived files;',len(bad),'mismatches')
for name in bad: print(name)
print('Running/rebuilding can legitimately change generated reports; verify this snapshot before doing so.')
sys.exit(bool(bad))
