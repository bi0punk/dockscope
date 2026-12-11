from __future__ import annotations

import json
import os
import stat

from dockscope.audit import AuditLog


def test_record_writes_jsonl(tmp_path) -> None:
    path = tmp_path / "audit.jsonl"
    audit = AuditLog(path)
    audit.record("list", detail={"count": 3})
    audit.record("action", target="web", result="ok", detail={"action": "restart"})

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    second = json.loads(lines[1])
    assert first["action"] == "list"
    assert first["detail"] == {"count": 3}
    assert second["target"] == "web"
    assert second["result"] == "ok"
    assert second["detail"] == {"action": "restart"}


def test_record_permissions(tmp_path) -> None:
    path = tmp_path / "audit.jsonl"
    AuditLog(path).record("list")
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600


def test_record_failure_is_swallowed(tmp_path, monkeypatch) -> None:
    path = tmp_path / "audit.jsonl"
    audit = AuditLog(path)

    def boom(*args, **kwargs):
        raise OSError("read-only filesystem")

    monkeypatch.setattr("dockscope.audit.os.open", boom)
    audit.record("list")  # must not raise
    assert not path.exists()
