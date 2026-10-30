"""Offline diagnostics and honest local delivery; no model calls or approvals."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import shutil
import sys
from pathlib import Path

from .layout import artifact_path
from .state import load_state, render_task_state, state_checksum, utc_now, write_json_atomic


def doctor():
    from .documents.parser import parser_version
    from .documents.contracts import DocumentError
    from .registry import validate_workflow_registry
    try:
        parser = parser_version()
    except DocumentError:
        parser = None
    version = importlib.metadata.version('research-review-agent')
    checks = {'python_3_11_or_newer': sys.version_info >= (3, 11),
              'pdf_parser': parser, 'pdf_renderer': shutil.which('pdftoppm'),
              'workflow_errors': validate_workflow_registry()}
    return {'version': version, 'platform': platform.system(), 'checks': checks,
            'ready': bool(checks['python_3_11_or_newer'] and parser and checks['pdf_renderer'] and not checks['workflow_errors']),
            'actions': ([] if parser else ["Install this package's [pdf] extra in the isolated environment."]) +
                       ([] if checks['pdf_renderer'] else ['Install Poppler to inspect PDF pages visually.']),
            'network_checked': False, 'credential_values_read': False,
            'scientific_validation': False}


def export_project(root: Path):
    from .documents.store import safe_path
    from .journal_tail import last_event
    from .validation import validate_project
    root = root.resolve()
    state = load_state(root)
    try:
        last = last_event(root / '.review/events.jsonl')
        consistent = last['state_sha256'] == state_checksum(last['state']) == state_checksum(state)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('RECOVERY_REQUIRED_BEFORE_EXPORT') from exc
    if not consistent:
        raise ValueError('RECOVERY_REQUIRED_BEFORE_EXPORT')
    issues = validate_project(root)
    blockers = [i.to_dict() for i in issues if i.severity == 'error']
    signed = False
    if state.get('writing_data'):
        from .writing.pipeline import WritingPipeline
        completion = WritingPipeline(root).completion(18)
        signed = completion['allowed']
        blockers += [{'code': 'writing_incomplete', 'message': b} for b in completion['blockers']]
    complete = all(p['status'] == 'completed' for p in state['phases'].values())
    status = 'human_reviewed' if signed and complete and not blockers else ('awaiting_review' if state.get('writing_data') else 'draft')
    # Export snapshots live separately from canonical projections and never change their hashes.
    directory = safe_path(root, 'output/delivery')
    directory.mkdir(parents=True, exist_ok=True)
    for relative, name in ((artifact_path('06_evidence/EVIDENCE_MATRIX.csv'), 'evidence.csv'),
                           (artifact_path('09_writing/DRAFT_LITERATURE_REVIEW.md'), 'review.md'),
                           (artifact_path('09_writing/references.bib'), 'references.bib')):
        source = safe_path(root, relative)
        target = safe_path(root, 'output/delivery/' + name)
        if source.is_file():
            target.write_bytes(source.read_bytes())
        elif target.exists():
            target.unlink()  # Remove only our obsolete snapshot, never canonical research data.
    files = []
    for p in sorted(directory.iterdir()):
        if p.name in {'manifest.json', 'DELIVERY.md'}:
            continue
        p = safe_path(root, str(p.relative_to(root)))
        if p.is_file():
            files.append({'path': str(p.relative_to(root)), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'bytes': p.stat().st_size})
    manifest = {'project_id': state['project_id'], 'state_sequence': state['seq'], 'generated_at': utc_now(),
                'status': status, 'blockers': blockers, 'files': files,
                'notice': 'Export is not approval. Traceability is not scientific correctness. Sources and review history remain in this project.'}
    write_json_atomic(safe_path(root, 'output/delivery/manifest.json'), manifest)
    safe_path(root, 'output/delivery/DELIVERY.md').write_text(
        '# Research delivery\n\nStatus: ' + status + '\n\n' + manifest['notice'] +
        '\n\nSee manifest.json for file hashes and blockers; see ../audit/ for available audit projections.\n', encoding='utf-8')
    render_task_state(root, state)
    return manifest
