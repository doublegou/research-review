"""Single project layout mapping. Logical names are private compatibility keys, not directories."""
LAYOUT_VERSION = "1"
AREAS = {'03_library/documents/files': 'papers', '03_library/documents': '.review/documents', '02_discovery/raw': '.review/discovery/raw', '02_discovery/http': '.review/discovery/http', '00_protocol': 'research/protocol', '01_search': 'research/search', '02_discovery': 'research/discovery', '03_library': 'research/library', '04_screening': 'research/screening', '05_reading_notes': 'research/notes', '06_evidence': 'research/evidence', '07_synthesis': 'research/synthesis', '08_argument': 'research/claims', '09_writing': 'output', '10_audit': 'output/audit', 'TASK_STATE.md': 'README.md', 'DECISIONS.md': 'research/DECISIONS.md'}

def artifact_path(logical: str) -> str:
    for old, new in AREAS.items():
        if logical == old or logical.startswith(old + "/"):
            return new + logical[len(old):]
    return logical

def map_resource(value):
    if isinstance(value, str):
        return artifact_path(value)
    if isinstance(value, list):
        return [map_resource(v) for v in value]
    if isinstance(value, dict):
        return {artifact_path(k): map_resource(v) for k, v in value.items()}
    return value


def downstream_directories():
    """Data areas that must remain empty before a Phase-0 question amendment."""
    names = [artifact_path(name) for name in AREAS if len(name) >= 3 and name[:2].isdigit() and name[2] == "_" and name[:2] != "00"]
    return tuple(dict.fromkeys([*names, "papers", ".review/documents", ".review/discovery"]))
