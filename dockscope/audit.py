from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_AUDIT_PATH = Path(
    os.environ.get(
        "DOCKSCOPE_AUDIT_LOG",
        str(Path.home() / ".local" / "state" / "dockscope" / "audit.jsonl"),
    )
).expanduser()


class AuditLog:
    """Append-only JSONL audit trail for DockScope operations.

    Audit failures never break the CLI/TUI: Docker operations are more important
    than telemetry, and the audit path may be read-only in some environments.
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path).expanduser() if path else DEFAULT_AUDIT_PATH

    def record(
        self,
        action: str,
        *,
        target: str = "",
        result: str = "ok",
        detail: dict | None = None,
    ) -> None:
        entry: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "target": target,
            "result": result,
        }
        if detail:
            entry["detail"] = detail
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(
                self.path,
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            )
            with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        except OSError:
            # Never let auditing break the operation.
            return
