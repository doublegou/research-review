"""Explicit verified migration; original bytes retained in a private recovery archive."""
import gzip
import hashlib
import json
import os
import tarfile
import shutil
from pathlib import Path
from . import compact_journal as cj
from .state import iter_events, state_checksum, load_state, write_json_atomic

def checksum(path):
    with path.open('rb') as h:return hashlib.file_digest(h,'sha256').hexdigest()
def verify_archive(root,receipt):
    archive=root/receipt['archive']
    if checksum(archive)!=receipt['archive_sha256']:raise ValueError('RECOVERY_ARCHIVE_CHANGED')
    found={}
    with tarfile.open(archive,'r:*') as tar:
        for m in tar:
            if not m.isfile() or m.name not in receipt['files']:raise ValueError('UNEXPECTED_ARCHIVE_MEMBER')
            with tar.extractfile(m) as h:found[m.name]=hashlib.file_digest(h,'sha256').hexdigest()
    if found!=receipt['files']:raise ValueError('RECOVERY_ARCHIVE_INCOMPLETE')

def optimize(root):
    root=Path(root);folder=root/'.review';receipt_path=folder/'journal-migration.json'
    if cj.active(root):
        receipt=json.loads(receipt_path.read_text())
        verify_archive(root,receipt)
        last=cj.last(root)
        if last['state_sha256']!=state_checksum(load_state(root)):raise ValueError('RECOVER_BEFORE_MIGRATION_CLEANUP')
    else:
        current=load_state(root)
        if current['phases']['0']['status']!='completed':raise ValueError('FINISH_PROTOCOL_BEFORE_JOURNAL_MIGRATION')
        paths=[folder/'events.jsonl',*sorted((folder/'backups').glob('state-*.json'))]
        if any(p.is_symlink() for p in paths):raise ValueError('MIGRATION_SYMLINK_UNSUPPORTED')
        files={str(p.relative_to(root)):checksum(p) for p in paths}
        archive=folder/'recovery/legacy-journal.tar.xz';archive.parent.mkdir(parents=True,exist_ok=True)
        temporary=archive.with_suffix('.tmp')
        with tarfile.open(temporary,'w:xz',preset=3) as tar:
            for p in paths:tar.add(p,arcname=str(p.relative_to(root)),recursive=False)
        os.replace(temporary,archive)
        receipt={'format':2,'archive':str(archive.relative_to(root)),'archive_sha256':checksum(archive),'files':files,'state_sha256':state_checksum(current),'seq':current['seq'],'status':'archive_verified_pending_activation'}
        verify_archive(root,receipt)
        build=folder/'journal-build.sqlite3';build.unlink(missing_ok=True)
        db=cj.create(build);previous=None;count=0
        try:
            for event in iter_events(root):
                if event['state_sha256']!=state_checksum(event['state']):raise ValueError('LEGACY_EVENT_CORRUPT')
                cj.append(db,event,previous);previous=event['state'];count+=1
            db.commit()
        finally:db.close()
        if previous is None or state_checksum(previous)!=state_checksum(current):raise ValueError('LEGACY_STATE_CONFLICT')
        # Validate every compressed row and delta before activation, not just its head.
        staging=root/'.review/migration-verification';staging.mkdir(exist_ok=True)
        checkroot=staging/'workspace';(checkroot/'.review').mkdir(parents=True,exist_ok=True)
        checkfile=checkroot/cj.NAME
        try:
            os.link(build,checkfile)
            last=None
            for last in cj.events(checkroot):pass
            if last['state_sha256']!=receipt['state_sha256']:raise ValueError('MIGRATION_REPLAY_MISMATCH')
        finally:checkfile.unlink(missing_ok=True)
        receipt['event_count']=count
        write_json_atomic(receipt_path,receipt)
        with build.open('rb') as h:os.fsync(h.fileno())
        os.replace(build,root/cj.NAME)  # activation; originals still intact on any earlier failure
    # Cleanup is resumable and only deletes bytes verified in the retained archive.
    for name,digest in receipt['files'].items():
        path=root/name
        if path.exists():
            if checksum(path)!=digest:raise ValueError('LEGACY_CHANGED_CLEANUP_REFUSED')
            path.unlink()
    receipt['status']='active_originals_archived';write_json_atomic(receipt_path,receipt)
    return {'status':receipt['status'],'seq':load_state(root)['seq'],'journal_bytes':(root/cj.NAME).stat().st_size,'recovery_archive_bytes':(root/receipt['archive']).stat().st_size,'scientific_state_changed':False}

def rollback(root):
    root=Path(root);receipt=json.loads((root/'.review/journal-migration.json').read_text())
    if cj.last(root)['state_sha256']!=receipt['state_sha256']:raise ValueError('NEW_EVENTS_PRESENT_ROLLBACK_REFUSED')
    verify_archive(root,receipt)
    from .amendments import atomic_bytes
    with tarfile.open(root/receipt['archive'],'r:*') as tar:
        for member in tar:
            target=root/member.name;target.parent.mkdir(parents=True,exist_ok=True)
            temporary=target.with_suffix(target.suffix+'.rollback')
            with tar.extractfile(member) as source,temporary.open('wb') as out:
                shutil.copyfileobj(source,out);out.flush();os.fsync(out.fileno())
            os.replace(temporary,target)
    os.replace(root/cj.NAME,root/'.review/recovery/rolled-back-journal.sqlite3')
    return {'status':'legacy_restored','seq':load_state(root)['seq']}
