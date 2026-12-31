"""Host Agents 입력 객체의 검증·병합(infra-automation filter_plugins/host_agents.py의 입력 절반을 옮겼다).

Asset 문서의 ``agents`` 절과 호스트별 에이전트 비밀(``secrets/assets/<호스트>/agents``)을 검사(필수 키, 제외할 수 없는 경로)하고
Git 표준 목록과 병합한다. 출처가 로컬 인벤토리 변수든 OpenBao든 같은 함수가 같은 규칙으로 검사한다. 문제는 예외가 아니라
메시지 목록으로 돌려준다(``no_log`` 뒤에 가려지지 않고 플레이북이 그대로 출력하게). 결과에는 비밀 값이 들어 있지 않다.
"""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_required import openbao_required_gaps

REQUIRED_KEYS = ("ingest_token", "rustfs_access_key", "rustfs_secret_key", "restic_password")
OPENBAO_SNAPSHOT_KEYS = (
    "openbao_snapshot_role_id",
    "openbao_snapshot_secret_id",
)  # agents.backup.openbao_snapshot이 있는 호스트에서만 필요하다
OTEL_ONLY_KEYS = ("ingest_token",)  # 수집 단계(enable_otelcol)가 켜진 호스트에서만 필요하다
LOG_STREAMS = ("security_logs", "system_logs", "app_logs")

# 글롭 의미(문자 클래스, 중괄호)를 옮기지 않는 문자와 수집기 표현식에 실린 따옴표·역슬래시는 앞에서 거절한다.
GLOB_UNSUPPORTED = re.compile(r"[\[\]{}\\^\"']")
_SERVICE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
# SQLite 스냅샷 대상: sqlite3 `.backup '<경로>'`와 셸 명령줄에 그대로 실려도 안전한 글자만 허용한다.
_SQLITE_PATH = re.compile(r"^/[A-Za-z0-9._/@+:%-]+$")
_CONTAINER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_HTTPS_ORIGIN = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]+)?")
_UUID = re.compile(r"[0-9a-fA-F-]{36}")
_BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_SECTIONS = (("backup_", "backup"), ("otel_", "otel"))


def _default_service(stream: str) -> str:
    return stream[: -len("_logs")] if stream.endswith("_logs") else stream


def _norm_path(path: Any) -> str:
    """중복 슬래시와 끝의 ``/``·``/*``·``/**``를 무시하고 비교한다."""
    value = re.sub(r"/+", "/", str(path).strip())
    value = re.sub(r"(/\*\*?)$", "", value)
    return value.rstrip("/") or "/"


def _covers(pattern: str, path: str) -> bool:
    """제외 항목이 경로와 같거나, 글롭으로 덮거나, 상위 디렉터리인가."""
    norm, target = _norm_path(pattern), _norm_path(path)
    return norm == target or fnmatch.fnmatchcase(target, norm) or target.startswith(norm.rstrip("/") + "/")


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _as_list(value: Any, key: str, errors: list[str]) -> list[Any]:
    if _is_blank(value):
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            errors.append(f"{key}: 목록이어야 합니다 (문자열 수신)")
            return []
    if not isinstance(value, list):
        errors.append(f"{key}: 목록이어야 합니다")
        return []
    return value


def _as_bool(value: Any, key: str, errors: list[str]) -> bool:
    if _is_blank(value):
        return False
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "yes", "1"):
        return True
    if text in ("false", "no", "0"):
        return False
    errors.append(f"{key}: true/false만 허용됩니다 (수신: {value!r})")
    return False


def _string_list(value: Any, key: str, errors: list[str]) -> list[str]:
    items = _as_list(value, key, errors)
    if [i for i in items if not isinstance(i, str) or not i.strip()]:
        errors.append(f"{key}: 비어 있지 않은 문자열만 허용됩니다")
    return [i.strip() for i in items if isinstance(i, str) and i.strip()]


def _dedupe(items: Iterable[Any]) -> list[Any]:
    seen: set[Any] = set()
    out: list[Any] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _label(flat_key: str) -> str:
    """저장 위치 이름: 평면 키(``backup_extra_paths``)를 Asset 문서의 절 경로(``agents.backup.extra_paths``)로 돌린다."""
    if flat_key in REQUIRED_KEYS:
        return flat_key
    for prefix, section in _SECTIONS:
        if flat_key.startswith(prefix):
            return f"agents.{section}.{flat_key[len(prefix) :]}"
    return flat_key


def valid_bucket(value: Any) -> bool:
    """S3 버킷 이름 규칙(소문자·숫자·점·하이픈 3~63자). 끝의 줄바꿈도 거른다."""
    return isinstance(value, str) and _BUCKET_NAME.fullmatch(value) is not None


def _sqlite_snapshot_paths(value: Any, errors: list[str], kv_path: str) -> list[str]:
    out: list[str] = []
    for path in _string_list(value, _label("backup_sqlite_snapshots"), errors):
        if not _SQLITE_PATH.match(path) or ".." in path.split("/") or path.endswith("/") or "//" in path:
            errors.append(
                "agents.backup.sqlite_snapshots: 안전한 절대 경로(영문·숫자·._/@+:%- 만, '..' 없음, 파일)여야 합니다: "
                f"{path} (OpenBao {kv_path})"
            )
        else:
            out.append(path)
    return out


def _etcd_containers(value: Any, errors: list[str], kv_path: str) -> list[str]:
    out = _string_list(value, _label("backup_etcd_snapshots"), errors)
    errors.extend(
        f"agents.backup.etcd_snapshots: 컨테이너 이름(영문·숫자·_.-)이어야 합니다: {name} (OpenBao {kv_path})"
        for name in out
        if not _CONTAINER_NAME.fullmatch(name)
    )
    return _dedupe(out)


def _openbao_snapshot_url(value: Any, secrets: Any, errors: list[str], kv_path: str) -> str:
    """``agents.backup.openbao_snapshot``의 url. 있으면 로그인 값(UUID)도 있어야 한다. 비밀 값은 메시지에 넣지 않는다."""
    if value is None:
        return ""
    url = value.get("url") if isinstance(value, dict) else None
    if not isinstance(url, str) or not _HTTPS_ORIGIN.fullmatch(url):
        errors.append(
            f"agents.backup.openbao_snapshot: url은 경로 없는 https://<호스트>[:포트]여야 합니다 (OpenBao {kv_path})"
        )
        return ""
    sec = secrets if isinstance(secrets, dict) else {}
    errors.extend(
        f"agents.backup.openbao_snapshot에 필요한 UUID가 없거나 잘못됨: {key} (OpenBao secrets/assets/<ns>/agents)"
        for key in OPENBAO_SNAPSHOT_KEYS
        if not _UUID.fullmatch(str(sec.get(key) or ""))
    )
    return url


def _flatten(agents: Any, secrets: Any) -> dict[str, Any]:
    """Asset 문서의 ``agents`` 절과 에이전트 비밀을 검증기가 읽는 평면 dict로 합친다(저장 형태 → 내부 키)."""
    flat: dict[str, Any] = {}
    for prefix, section in _SECTIONS:
        body = agents.get(section) if isinstance(agents, dict) else None
        for key, value in body.items() if isinstance(body, dict) else ():
            flat[prefix + key] = value
    # 스키마상 항목은 {path: ...}, {container: ...} 오브젝트다
    for key, field in (("backup_sqlite_snapshots", "path"), ("backup_etcd_snapshots", "container")):
        snaps = flat.get(key)
        if isinstance(snaps, list):
            flat[key] = [i.get(field, "") if isinstance(i, dict) else i for i in snaps]
    sec = secrets if isinstance(secrets, dict) else {}
    for key in REQUIRED_KEYS:
        if key in sec:
            flat[key] = sec[key]
    return flat


def _home_log_dirs(logs: list[dict[str, Any]]) -> list[str]:
    """수집 경로 중 /home 아래에 있는 것의 디렉터리 목록(otelcol 유닛의 ProtectHome 아래에서 읽기 전용으로 노출할 곳)."""
    dirs: list[str] = []
    for entry in logs:
        path = entry["path"]
        if not path.startswith("/home/") or ".." in path.split("/"):
            continue
        static = re.split(r"[*?]", path, maxsplit=1)[0]
        directory = static.rsplit("/", 1)[0] if "/" in static else ""
        if directory.count("/") >= 2:
            dirs.append(directory)
    return _dedupe(sorted(dirs))


def shared_errors(doc: Any, name: str) -> list[str]:
    """공유 Service 문서(``inventory/services/<name>``)는 있어야 하고 ``url``을 가져야 한다."""
    if not isinstance(doc, dict) or _is_blank(doc.get("url")):
        return [f"공유 설정 누락 또는 url 없음: inventory/services/{name}"]
    return []


def secrets_of(secrets: Any) -> dict[str, Any]:
    """에이전트가 쓰는 호스트별 비밀만(``no_log`` 태스크에서 부른다)."""
    sec = secrets if isinstance(secrets, dict) else {}
    return {key: sec[key] for key in REQUIRED_KEYS + OPENBAO_SNAPSHOT_KEYS if not _is_blank(sec.get(key))}


def openbao_gaps(docs: Mapping[str, Any], required: Mapping[str, Any]) -> list[str]:
    """읽은 문서(``{패턴: 문서}``)가 ``monitoring_openbao_required`` 선언을 채우는지 본다. 이름만 돌려준다(값은 아님)."""
    return openbao_required_gaps(docs, required, scope="docs", missing_doc="doc", blank="blank")


def _extra_log(entry: Any, errors: list[str], logs: list[dict[str, Any]]) -> None:
    service = None
    if isinstance(entry, str) and entry.strip():
        path, stream = entry.strip(), "app_logs"
    elif isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry["path"].strip():
        path, stream = entry["path"].strip(), entry.get("stream") or "app_logs"
        service = entry.get("service")
    else:
        errors.append("agents.otel.extra_logs: glob 문자열 또는 {path, stream} 항목만 허용됩니다")
        return
    if not path.startswith("/"):
        errors.append(f"agents.otel.extra_logs: 절대 경로여야 합니다: {path}")
    elif stream not in LOG_STREAMS:
        errors.append(f"agents.otel.extra_logs: 알 수 없는 stream {stream!r} ({', '.join(LOG_STREAMS)}): {path}")
    elif GLOB_UNSUPPORTED.search(path):
        errors.append(f"agents.otel.extra_logs: 지원하지 않는 글롭 문법입니다 ([ ] {{ }} \\ ^ 따옴표 제외): {path}")
    elif service is not None and not (isinstance(service, str) and _SERVICE_NAME.match(service)):
        errors.append(
            f"agents.otel.extra_logs: service는 소문자·숫자·.-_ 로 된 이름이어야 합니다 ({service!r}): {path}"
        )
    elif not any(entry_["path"] == path for entry_ in logs):
        logs.append({"path": path, "stream": stream, "service": service or _default_service(stream)})


def resolve_inputs(  # noqa: PLR0912, PLR0917 - Jinja 필터 인자는 위치 인자이고 검증 항목이 많다
    agents: Any,
    secrets: Any,
    standard_logs: Iterable[str] | None,
    security_paths: Iterable[str] | None,
    mandatory_backup_paths: Iterable[str] | None,
    kv_path: str = "inventory/assets/<ns>",
    shared: Mapping[str, Any] | None = None,
    service_map: Mapping[str, str] | None = None,
    otel_enabled: bool = True,
) -> dict[str, Any]:
    """Asset 문서 ``agents`` 절과 에이전트 비밀을 검증하고 Git 표준과 병합한다.

    ``{'errors': [...], ...병합 결과...}``를 돌려준다. 병합 결과에는 비밀 값이 없다. 필수 키 누락과 ``security_logs`` 경로·
    필수 백업 경로를 겨냥한 제외는 오류다(fail-closed: 호출자가 호스트를 바꾸기 전에 실패시킨다). ``otel_enabled``가
    false(수집 단계 스위치 꺼짐)면 otelcol 전용 키는 요구하지 않는다.
    """
    kv = _flatten(agents, secrets)
    errors: list[str] = []
    for name, doc in sorted((shared or {}).items()):
        errors.extend(shared_errors(doc, name))
    for key in REQUIRED_KEYS:
        if key in OTEL_ONLY_KEYS and not otel_enabled:
            continue
        if _is_blank(kv.get(key)):
            errors.append(f"필수 키 누락: {key} (OpenBao secrets/assets/<ns>/agents)")

    security = list(security_paths or [])
    extra_logs_in = _as_list(kv.get("otel_extra_logs"), _label("otel_extra_logs"), errors)
    exclude_logs = _string_list(kv.get("otel_exclude_logs"), _label("otel_exclude_logs"), errors)
    extra_paths = _string_list(kv.get("backup_extra_paths"), _label("backup_extra_paths"), errors)
    exclude_paths = _string_list(kv.get("backup_exclude_paths"), _label("backup_exclude_paths"), errors)
    pre_hooks = _string_list(kv.get("backup_pre_hooks"), _label("backup_pre_hooks"), errors)
    sqlite_snapshots = _sqlite_snapshot_paths(kv.get("backup_sqlite_snapshots"), errors, kv_path)
    etcd_snapshots = _etcd_containers(kv.get("backup_etcd_snapshots"), errors, kv_path)
    openbao_snapshot_url = _openbao_snapshot_url(kv.get("backup_openbao_snapshot"), secrets, errors, kv_path)
    backup_bucket = kv.get("backup_bucket")
    if _is_blank(backup_bucket):
        backup_bucket = ""
    elif not valid_bucket(backup_bucket):
        errors.append(
            f"agents.backup.bucket: S3 버킷 이름 규칙(소문자·숫자·점·하이픈 3~63자)을 지켜야 합니다 (OpenBao {kv_path})"
        )
        backup_bucket = ""
    docker_metrics = _as_bool(kv.get("otel_docker_metrics"), _label("otel_docker_metrics"), errors)
    container_logs = _as_bool(kv.get("otel_container_logs"), _label("otel_container_logs"), errors)
    app_telemetry = _as_bool(kv.get("otel_app_telemetry"), _label("otel_app_telemetry"), errors)

    for path in exclude_logs:
        if any(_covers(path, sec) for sec in security):
            errors.append(
                f"agents.otel.exclude_logs: security_logs 경로는 제외할 수 없습니다: {path} (OpenBao {kv_path})"
            )
    mandatory = [_norm_path(p) for p in (mandatory_backup_paths or [])]
    for path in exclude_paths:
        norm = _norm_path(path)
        if any(norm == m or m.startswith(norm.rstrip("/") + "/") for m in mandatory):
            errors.append(
                f"agents.backup.exclude_paths: 필수 백업 경로는 제외할 수 없습니다: {path} (OpenBao {kv_path})"
            )
    for path in extra_paths:
        if not path.startswith("/"):
            errors.append(f"agents.backup.extra_paths: 절대 경로여야 합니다: {path}")

    services = service_map or {}
    logs: list[dict[str, Any]] = []
    for p in _dedupe(standard_logs or []):
        if any(_covers(x, p) for x in exclude_logs):
            continue
        stream = "security_logs" if p in security else "system_logs"
        if GLOB_UNSUPPORTED.search(p):
            errors.append(f"otel_system_logs: 지원하지 않는 글롭 문법입니다 ([ ] {{ }} \\ ^ 따옴표 제외): {p}")
            continue
        logs.append({"path": p, "stream": stream, "service": services.get(p) or _default_service(stream)})
    for entry in extra_logs_in:
        _extra_log(entry, errors, logs)

    return {
        "errors": errors,
        "otel_logs": logs,
        "otel_home_log_dirs": _home_log_dirs(logs),
        "otel_docker_metrics": docker_metrics,
        "otel_container_logs": container_logs,
        "otel_app_telemetry": app_telemetry,
        "backup_paths": _dedupe(list(mandatory_backup_paths or []) + extra_paths),
        "backup_exclude_paths": _dedupe(exclude_paths),
        "backup_pre_hooks": pre_hooks,
        "backup_sqlite_snapshots": _dedupe(sqlite_snapshots),
        "backup_etcd_snapshots": etcd_snapshots,
        "backup_openbao_snapshot_url": openbao_snapshot_url,
        "backup_bucket": backup_bucket,
    }
