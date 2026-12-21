"""Check a private Tabby snapshot or restore to a NEW path. Never overwrite live data."""
import argparse,sqlite3,os
from contextlib import closing
from pathlib import Path

def verify(db):
    if db.execute('pragma integrity_check').fetchone()!=('ok',): raise ValueError('Integrity check failed')
    if db.execute('pragma user_version').fetchone()[0]>26: raise ValueError('Newer schema')
    for table in ('samples','events'):
        print(table,db.execute('select count(*) from '+table).fetchone()[0])
    cols={row[1] for row in db.execute('pragma table_info(samples)')}
    if not {'ts','id','t','h','ah','signal'}<=cols: raise ValueError('Unknown schema')

def copy(source,target=None):
    with closing(sqlite3.connect(Path(source).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        verify(db)
        if target:
            if any(Path(str(target)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
                raise FileExistsError('Destination has SQLite sidecar files')
            os.close(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600))
            try:
                with closing(sqlite3.connect(target)) as out:
                    db.backup(out,pages=512)
                    verify(out)
            except Exception:
                Path(target).unlink()
                raise
    print('Verified',target or source)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('destination',type=Path,nargs='?')
    a=p.parse_args()
    copy(a.source,a.destination)
