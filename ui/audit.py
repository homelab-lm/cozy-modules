"""Structured audit events for cluster logs and optional append-only files."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from collections import deque
from pathlib import Path
from typing import Any


class AuditError(RuntimeError):
    """The audit sink could not record an event."""


class AuditLog:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.logger = logging.getLogger("cozy_modules.audit")

    def record(self, *, principal: str, auth_mode: str, action: str, operation: str, outcome: str,
               module: str | None, resource_version: str | None) -> None:
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "principal": principal,
            "authMode": auth_mode,
            "action": action,
            "operation": operation,
            "outcome": outcome,
            "module": module,
            "resourceVersion": resource_version,
        }
        encoded = json.dumps(event, separators=(",", ":"), sort_keys=True)
        self.logger.info(encoded)
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(encoded + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as error:
            raise AuditError("The audit log is unavailable") from error

    def export(self, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 500:
            raise AuditError("Audit limit must be between 1 and 500")
        if self.path is None:
            return []
        try:
            if not self.path.is_file():
                return []
            lines = deque(maxlen=limit)
            with self.path.open(encoding="utf-8") as stream:
                for line in stream:
                    if line.strip():
                        lines.append(line)
            records = [json.loads(line) for line in lines]
        except (OSError, json.JSONDecodeError) as error:
            raise AuditError("The audit log cannot be exported") from error
        return records[-limit:]
