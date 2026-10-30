"""Transactional local delta journal. SQLite is internal storage, never an approval source.

Legacy journal remains readable until an explicit, verified migration. Every row
is hash chained; compressed deltas and checkpoints are checksummed before replay.
"""
import copy
from contextlib import contextmanager
import gzip
import hashlib
import json
import sqlite3
from pathlib import Path
from .state import canonical_json, state_checksum

NAME = '.review/journal.sqlite3'
INTERVAL = 100

def sha(raw): return hashlib.sha256(raw).hexdigest()
def active(root): return (Path(root)/NAME).is_file()
@contextmanager
def connection(root):
    db=sqlite3.connect(Path(root)/NAME)
    db.execute('PRAGMA synchronous=FULL')
    try:
        with db:yield db
    finally:db.close()

def delta(old,new,path=()):
    if old==new:return []
    if isinstance(old,dict) and isinstance(new,dict):
        result=[['delete',list(path)+( [k] )] for k in old.keys()-new.keys()]
        for k,v in new.items():
            result.extend(delta(old[k],v,(*path,k)) if k in old else [['set',list((*path,k)),v]])
        return result
    if isinstance(old,list) and isinstance(new,list) and len(new)>=len(old) and new[:len(old)]==old:
        return [['append',list(path),new[len(old):]]]
    return [['set',list(path),new]]

def apply(state,ops):
    for op in ops:
        kind,path=op[:2]
        if not path:
            if kind!='set':raise ValueError('INVALID_ROOT_DELTA')
            state=copy.deepcopy(op[2]);continue
        target=state
        for key in path[:-1]:target=target[key]
        key=path[-1]
        if kind=='delete':del target[key]
        elif kind=='set':target[key]=copy.deepcopy(op[2])
        elif kind=='append':target[key].extend(copy.deepcopy(op[2]))
        else:raise ValueError('INVALID_DELTA')
    return state

def create(path):
    db=sqlite3.connect(path)
    db.execute('PRAGMA synchronous=FULL')
    db.execute('CREATE TABLE events(seq INTEGER PRIMARY KEY, header TEXT NOT NULL, body BLOB NOT NULL, previous_hash TEXT NOT NULL, hash TEXT NOT NULL, checkpoint INTEGER NOT NULL)')
    return db

def rows_checked(db):
    previous='';sequence=None
    for row in db.execute('SELECT seq,header,body,previous_hash,hash,checkpoint FROM events ORDER BY seq'):
        seq,header,body,prev,digest,checkpoint=row
        if (sequence is not None and seq!=sequence+1) or prev!=previous or sha(header.encode()+body+prev.encode())!=digest:
            raise ValueError('COMPACT_JOURNAL_INTEGRITY_ERROR')
        if json.loads(header)['seq']!=seq:raise ValueError('COMPACT_SEQUENCE_MISMATCH')
        previous=digest;sequence=seq
        yield row

def append(db,event,previous_state):
    header={k:v for k,v in event.items() if k!='state'}
    checkpoint=previous_state is None or event['seq']%INTERVAL==0
    body=gzip.compress(canonical_json(event['state'] if checkpoint else delta(previous_state,event['state'])).encode(),compresslevel=1,mtime=0)
    last=db.execute('SELECT seq,hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
    if last and event['seq']!=last[0]+1:raise ValueError('COMPACT_SEQUENCE_CONFLICT')
    prior=last[1] if last else '';text=canonical_json(header)
    db.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',(event['seq'],text,body,prior,sha(text.encode()+body+prior.encode()),int(checkpoint)))

def events(root,all_states=True):
    with connection(root) as db:
        rows=list(rows_checked(db))
    if not rows:raise ValueError('EMPTY_COMPACT_JOURNAL')
    if not all_states:
        start=max(i for i,r in enumerate(rows) if r[-1]);rows=rows[start:]
    state=None
    for seq,header,body,prev,digest,checkpoint in rows:
        value=json.loads(gzip.decompress(body))
        state=value if checkpoint else apply(state,value)
        event=json.loads(header)
        if all_states or seq==rows[-1][0]:
            if state_checksum(state)!=event['state_sha256']:raise ValueError('COMPACT_STATE_CHECKSUM_MISMATCH')
        if all_states or seq==rows[-1][0]:
            event['state']=copy.deepcopy(state)
            yield event

def last(root):return next(events(root,False))
def persist(root,event):
    previous=last(root)['state']
    if event['seq']!=previous['seq']+1:raise ValueError('COMPACT_STALE_WRITER')
    with connection(root) as db:append(db,event,previous)
