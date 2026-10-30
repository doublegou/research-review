"""One-call verified read reuse; no disk cache or cached approvals across commands.

The CLI holds the existing project lock. A stat-fingerprint snapshot of every
project file detects external edits/additions/deletions before commit and before
return. Native state/export writes are explicitly accounted for. File contents
and source hashes still pass their original validators on first access.
"""
from functools import wraps
from pathlib import Path
from ..documents.store import digest
from ..journal_tail import fingerprint

class Snapshot:
    def __init__(self, root):
        self.root=root
        self.expected=self.capture()
    def capture(self):
        result={}
        for p in self.root.rglob('*'):
            if p.name in {'operation.lock','writer.lock'}:continue
            if p.is_file() or p.is_symlink():
                result[str(p.relative_to(self.root))]=(fingerprint(p.lstat()),fingerprint(p.stat()))
        return result
    def verify(self):
        if self.capture()!=self.expected:
            raise ValueError('READING_INPUT_CHANGED_DURING_OPERATION: reload and revalidate')
    def accept_writes(self,paths):
        current=self.capture()
        for name in set(current)|set(self.expected):
            if current.get(name)!=self.expected.get(name) and name not in paths:
                raise ValueError('READING_INPUT_CHANGED_DURING_OPERATION:'+name)
        self.expected=current


def operation(fn):
    @wraps(fn)
    def wrapped(self,*args,**kwargs):
        if getattr(self,'_reading_operation_depth',0):return fn(self,*args,**kwargs)
        self._reading_operation_depth=1
        restored=[]
        snapshot=None
        try:
            snapshot=Snapshot(self.root)
            self._reading_snapshot=snapshot
            self._reading_caches=[]
            for obj,names in ((self,('context','corpus','source','dependencies','stale','inspect','validate','completion')),
                              (self.dp,('lookup','_document_file','_read_parse')),
                              (self.dp.store,('load',))):
                for name in names:
                    original=getattr(obj,name);cache={};self._reading_caches.append(cache)
                    def cached(*a,_original=original,_cache=cache,**kw):
                        key=digest([a,kw])
                        if key not in _cache:_cache[key]=_original(*a,**kw)
                        return _cache[key]
                    restored.append((obj,name,original));setattr(obj,name,cached)
            result=fn(self,*args,**kwargs)
            snapshot.verify()
            return result
        finally:
            for obj,name,original in reversed(restored):setattr(obj,name,original)
            self._reading_snapshot=None;self._reading_caches=[];self._reading_operation_depth=0
    return wrapped
