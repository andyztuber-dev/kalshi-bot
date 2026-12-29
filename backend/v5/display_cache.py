"""Only the regenerable dashboard snapshot lives outside the journal volume."""
from pathlib import Path
import hashlib
import json
import shutil

def directory(root):
    root=Path(root).resolve()
    if Path('/data') not in root.parents and root!=Path('/data'):
        return root
    return Path('/tmp')/('panel-'+hashlib.sha256(str(root).encode()).hexdigest()[:16])

def publish(root,snapshot):
    path=directory(root)
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    body=json.dumps(snapshot,allow_nan=False,separators=(',',':'))
    tmp=path/'status.tmp'
    tmp.write_text(body)
    tmp.replace(path/'status.json')

def read(root):
    return json.loads((directory(root)/'status.json').read_text())

def usage(root):
    total,used,free=shutil.disk_usage(root)
    return dict(total=total,used=used,free=free,alert=free*5<=total,
                percent=round(100*(total-free)/total,2))
