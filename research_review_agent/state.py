from __future__ import annotations

from research_review_agent.layout import artifact_path

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .constants import PHASES


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def state_checksum(state: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(state).encode("utf-8")).hexdigest()


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def new_state(project_id: str, question: str, domain: str) -> dict[str, Any]:
    phases = {
        str(index): {
            "name": name,
            "status": "in_progress" if index == 0 else "pending",
            "updated_at": None,
            "note": "",
        }
        for index, name in enumerate(PHASES)
    }
    return {
        "schema_version": "1.0.0",
        "workflow_registry_version": "1.0.0",
        "project_id": project_id,
        "research_question": question,
        "domain": domain,
        "seq": 0,
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "phases": phases,
        "gate_results": {},
    }


def load_state(project_root: Path) -> dict[str, Any]:
    from .amendments import assert_available
    assert_available(project_root)
    path = project_root / ".review/state.json"
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def render_task_state(project_root: Path, state: dict[str, Any]) -> None:
    import warnings
    groups = [("方案", 0, 2), ("文献", 3, 6), ("证据", 7, 8),
              ("论证", 9, 12), ("写作与核查", 13, 18)]
    current = next((i for i in range(len(PHASES)) if state["phases"][str(i)]["status"] != "completed"), None)
    current_group = next((g[0] for g in groups if current is not None and g[1] <= current <= g[2]), "所有工作已完成")
    status_labels = {"completed": "已完成", "blocked": "待处理", "in_progress": "进行中", "pending": "未开始"}
    lines = ["# 研究项目", "", f"研究问题：{state['research_question']}", "",
             f"项目：`{state['project_id']}` · 记录序号：{state['seq']} · 更新：{state['updated_at']}", "",
             f"当前：{current_group}", "",
             "继续研究：在本目录打开新聊天，对助手说“继续这个研究项目”。", "",
             "| 工作 | 状态 |", "|---|---|"]
    for label, start, end in groups:
        statuses = [state['phases'][str(i)]['status'] for i in range(start, end + 1)]
        status = 'completed' if all(x == 'completed' for x in statuses) else ('blocked' if 'blocked' in statuses else ('in_progress' if any(x != 'pending' for x in statuses) else 'pending'))
        lines.append(f"| {label} | {status_labels[status]} |")
    lines += ["", "## 待处理", "", "以下反映最近保存的检查结果；继续研究时，助手会重新核对当前状态。"]
    failed = [(k,v) for k,v in state.get('gate_results', {}).items() if v.get('status') == 'fail']
    lines += [f"- {v.get('message', '')}" for _,v in failed] or [
        "- 请助手核对正式记录，说明下一项工作和需要你决定的事项。" if current is not None
        else "- 流程已完成，可查看成果与审核记录。"]
    lines += ["", "## 材料入口", "", "- [研究方案](research/protocol/REVIEW_PROTOCOL.md)",
              "- [纳入与排除标准](research/protocol/INCLUSION_EXCLUSION.md)", "- [论文](papers/)", "- [研究材料](research/)",
              "- [成果](output/)", "- [研究决定](research/DECISIONS.md)", "",
              "本页是自动生成的导航；结构有效不等于科研审核通过。"]
    try:
        path = project_root / artifact_path("TASK_STATE.md")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as exc:
        warnings.warn(f"PROJECT_VIEW_REFRESH_FAILED: {exc}. Run status to rebuild.", RuntimeWarning)


def persist_state(project_root: Path, state: dict[str, Any], event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    state_path = project_root / ".review/state.json"
    backup_dir = project_root / ".review/backups"
    from . import compact_journal
    compact = compact_journal.active(project_root)
    backup_dir.mkdir(parents=True, exist_ok=True)
    if state_path.exists() and not compact:
        try:
            previous = json.loads(state_path.read_text(encoding="utf-8"))
            previous_seq = int(previous.get("seq", 0))
            write_json_atomic(backup_dir / f"state-{previous_seq:06d}.json", previous)
        except (json.JSONDecodeError, OSError, ValueError):
            pass

    state["seq"] = int(state.get("seq", 0)) + 1
    state["updated_at"] = utc_now()
    event = {
        "seq": state["seq"],
        "timestamp": state["updated_at"],
        "event": event_type,
        "payload": payload or {},
        "state": state,
        "state_sha256": state_checksum(state),
    }
    if compact:
        compact_journal.persist(project_root, event)
        write_json_atomic(state_path, state)
        render_task_state(project_root, state)
        return state
    events_path = project_root / ".review/events.jsonl"
    events_path.parent.mkdir(parents=True, exist_ok=True)
    event_text = canonical_json(event) + "\n"
    with events_path.open("a", encoding="utf-8") as handle:
        before_append = os.fstat(handle.fileno())
        handle.write(event_text)
        handle.flush()
        os.fsync(handle.fileno())
        after_append = os.fstat(handle.fileno())
    # Optional in-process read optimization, never an authority for state/gates.
    from .journal_tail import remember_append
    remember_append(events_path, before_append, after_append, event_text)
    write_json_atomic(state_path, state)
    render_task_state(project_root, state)
    return state


def recover_state(project_root: Path) -> dict[str, Any]:
    from .amendments import recover_amendment
    recover_amendment(project_root)
    from . import compact_journal
    if compact_journal.active(project_root):
        recovered = compact_journal.last(project_root)["state"]
        write_json_atomic(project_root / ".review/state.json", recovered)
        render_task_state(project_root, recovered)
        return recovered
    events_path = project_root / ".review/events.jsonl"
    if not events_path.exists():
        raise ValueError("No event journal is available for recovery.")
    recovered: dict[str, Any] | None = None
    with events_path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                candidate = event["state"]
                if event["state_sha256"] != state_checksum(candidate):
                    continue
                if recovered is None or int(candidate["seq"]) > int(recovered["seq"]):
                    recovered = candidate
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                continue
    if recovered is None:
        raise ValueError("The event journal contains no valid state snapshot.")
    write_json_atomic(project_root / ".review/state.json", recovered)
    render_task_state(project_root, recovered)
    return recovered



def iter_events(root):
    from . import compact_journal
    if compact_journal.active(root):
        yield from compact_journal.events(root)
    else:
        with (Path(root)/'.review/events.jsonl').open(encoding='utf-8') as handle:
            for line in handle:
                if line.strip():yield json.loads(line)
