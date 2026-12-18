"""Backup repository maintenance helpers (Repo Maintenance, BAK-070~BAK-090).

Pure functions keep the retention policy, maintenance mode selection, event contract and preview summary
testable without Ansible or a real restic repository. The Jinja filter adapters expose the same functions to
``roles/backup/tasks/maintenance.yml``.
"""

from __future__ import annotations

import datetime
import json
import re
import zoneinfo
from collections.abc import Callable, Mapping, Sequence
from typing import Any

ERROR_MAX = 500
SUBSET_MODES = ("auto", "always", "never")
MODES = ("full", "check", "preview")
_DELTA = re.compile(r"^(?:(\d+) days?, )?(\d+):(\d{2}):(\d{2})(?:\.\d+)?$")


def backup_maintenance_subset_due(date_iso: str, mode: str = "auto", tz: str = "Asia/Seoul") -> bool:
    """Whether this run adds ``check --read-data-subset=10%``.

    ``auto``: only on the first Sunday of the month (Sunday and day-of-month <= 7).
    ``always`` / ``never`` let a manual Semaphore run force or skip it. The local calendar day is judged in
    ``tz`` (the schedule timezone), not in UTC.
    """
    selected = backup_maintenance_subset_mode(mode)
    if selected != "auto":
        return selected == "always"
    text = str(date_iso)
    if len(text) > 10:  # full timestamp (e.g. UTC "now"): the schedule is Sunday 05:00 local
        stamp = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(zoneinfo.ZoneInfo(tz))
        day = stamp.date()
    else:
        day = datetime.date.fromisoformat(text)
    return day.weekday() == 6 and day.day <= 7


def backup_maintenance_subset_mode(mode: str | None) -> str:
    """Normalize and validate ``backup_maintenance_read_subset`` (``auto``/``always``/``never``)."""
    selected = str(mode or "auto").lower()
    if selected not in SUBSET_MODES:
        raise ValueError(f"backup_maintenance_read_subset must be one of {', '.join(SUBSET_MODES)}: {mode!r}")
    return selected


def backup_maintenance_mode(mode: str | None) -> str:
    """Normalize and validate ``backup_maintenance_mode`` (``full``/``check``/``preview``)."""
    selected = str(mode or "full").lower()
    if selected not in MODES:
        raise ValueError(f"backup_maintenance_mode must be one of {', '.join(MODES)}: {mode!r}")
    return selected


def _duration_seconds(delta: Any) -> int:
    match = _DELTA.match(str(delta or "").strip())
    if not match:
        return 0
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _clean(text: Any) -> str:
    """Printable ASCII only (one JSON line, no control characters), last non-empty lines, <= ERROR_MAX."""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    flat = " | ".join(lines[-3:])
    return re.sub(r"[^\x20-\x7e]", " ", flat)[-ERROR_MAX:]


def backup_maintenance_event(result: Mapping[str, Any], host: str, command: str) -> dict[str, Any]:
    """The fixed ``job=maintenance`` backup_logs event for one host x command.

    ``result`` is the registered ``ansible.builtin.command`` result (rc, delta, stderr, stdout, msg).
    """
    success = result.get("rc", 1) == 0
    error = "" if success else _clean(result.get("stderr") or result.get("stdout") or result.get("msg"))
    return {
        "job": "maintenance",
        "host": host,
        "command": command,
        "success": success,
        "duration": _duration_seconds(result.get("delta")),
        "error": error,
    }


def backup_maintenance_events(steps: Sequence[Mapping[str, Any]], host: str) -> list[dict[str, Any]]:
    """Events for executed steps (``[{command, result}]``); skipped steps emit nothing."""
    events = []
    for step in steps:
        result = step["result"]
        if not result.get("skipped"):
            events.append(backup_maintenance_event(result, host, str(step["command"])))
    return events


def backup_maintenance_failed(results: Sequence[Mapping[str, Any] | None]) -> bool:
    """True when any executed (non-skipped) step failed."""
    return any(r and not r.get("skipped") and r.get("rc", 1) != 0 for r in results)


def backup_maintenance_preview_counts(stdout: Any) -> dict[str, int]:
    """Sum keep/remove snapshot counts from ``restic forget --dry-run --json`` output.

    restic prints a JSON array of forget groups (``[{keep: [...], remove: [...]}]``); no snapshots prints
    nothing. Malformed output is an error rather than silently reporting zero removals.
    """
    text = str(stdout or "").strip()
    if not text:
        return {"keep": 0, "remove": 0}
    try:
        groups = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("restic forget --dry-run --json 출력을 해석할 수 없습니다") from exc
    if not isinstance(groups, list):
        raise ValueError("restic forget --dry-run --json 출력은 목록이어야 합니다")
    keep = 0
    remove = 0
    for group in groups:
        if not isinstance(group, Mapping):
            raise ValueError("restic forget --dry-run --json 그룹이 객체가 아닙니다")
        keep += len(group.get("keep") or [])
        remove += len(group.get("remove") or [])
    return {"keep": keep, "remove": remove}


class FilterModule:
    def filters(self) -> dict[str, Callable[..., Any]]:
        return {
            "backup_maintenance_subset_due": backup_maintenance_subset_due,
            "backup_maintenance_subset_mode": backup_maintenance_subset_mode,
            "backup_maintenance_mode": backup_maintenance_mode,
            "backup_maintenance_event": backup_maintenance_event,
            "backup_maintenance_events": backup_maintenance_events,
            "backup_maintenance_failed": backup_maintenance_failed,
            "backup_maintenance_preview_counts": backup_maintenance_preview_counts,
        }
