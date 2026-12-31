"""Host Agents 입력 객체의 검증·병합 규칙(필터 계약). 출처(로컬 인벤토리 변수·OpenBao)와 무관하게 같은 함수다."""

import json

import pytest
from ansible_collections.ppzxc.provisioning.plugins.filter.host_agents import FilterModule

_f = FilterModule().filters()
host_agents_resolve_inputs = _f["host_agents_resolve_inputs"]
host_agents_secrets = _f["host_agents_secrets"]
host_agents_valid_bucket = _f["host_agents_valid_bucket"]


# --------------------------------------------------------------------------
# Agents KV merge / validation (filter contract)
# --------------------------------------------------------------------------

STANDARD = ["/var/log/messages", "/var/log/secure", "/var/log/audit/audit.log", "/var/log/cron*"]
SECURITY = ["/var/log/secure", "/var/log/audit/audit.log"]
MANDATORY = ["/etc", "/var/spool/cron", "/usr/local/bin"]
REQUIRED = {
    "ingest_token": "tok-o2-ingest-0001",
    "rustfs_access_key": "rfs-access-0002",
    "rustfs_secret_key": "rfs-secret-0003",
    "restic_password": "restic-pass-0004",
}


SERVICES = {
    "/var/log/messages": "syslog",
    "/var/log/secure": "auth",
    "/var/log/audit/audit.log": "audit",
    "/var/log/cron*": "cron",
}


_SECRET_KEYS = set(REQUIRED)
_LABELS = {
    "otel_exclude_logs": "agents.otel.exclude_logs",
    "backup_exclude_paths": "agents.backup.exclude_paths",
    "otel_app_telemetry": "agents.otel.app_telemetry",
}


def _stored(flat):
    """테스트가 쓰는 평면 키(`backup_extra_paths`, `otel_*`, 비밀)를 저장 형태(agents 절, 비밀 문서)로 나눈다."""
    agents, secrets = {}, {}
    for key, value in flat.items():
        if key in _SECRET_KEYS:
            secrets[key] = value
            continue
        for prefix, section in (("backup_", "backup"), ("otel_", "otel")):
            if key.startswith(prefix):
                agents.setdefault(section, {})[key[len(prefix) :]] = value
                break
    return agents, secrets


def _filter(flat, *args, **kwargs):
    agents, secrets = _stored(flat)
    return host_agents_resolve_inputs(agents, secrets, *args, **kwargs)


def _resolve(**kv):
    return _filter(dict(REQUIRED, **kv), STANDARD, SECURITY, MANDATORY, "inventory/assets/h", service_map=SERVICES)


def test_absent_overrides_mean_git_standard_only():
    res = _resolve()
    assert res["errors"] == []
    assert res["otel_logs"] == [
        {"path": "/var/log/messages", "stream": "system_logs", "service": "syslog"},
        {"path": "/var/log/secure", "stream": "security_logs", "service": "auth"},
        {"path": "/var/log/audit/audit.log", "stream": "security_logs", "service": "audit"},
        {"path": "/var/log/cron*", "stream": "system_logs", "service": "cron"},
    ]
    assert res["backup_paths"] == MANDATORY
    assert (res["otel_docker_metrics"], res["backup_exclude_paths"], res["backup_pre_hooks"]) == (False, [], [])
    assert res["backup_sqlite_snapshots"] == []
    assert res["otel_container_logs"] is False
    assert res["otel_app_telemetry"] is False


def test_app_telemetry_flag_is_opt_in_and_accepts_string_booleans():
    assert _resolve(otel_app_telemetry="true")["otel_app_telemetry"] is True
    assert _resolve(otel_app_telemetry=True)["otel_app_telemetry"] is True
    assert _resolve(otel_app_telemetry="false")["otel_app_telemetry"] is False


def test_app_telemetry_flag_that_is_not_boolean_fails_naming_the_key():
    res = _resolve(otel_app_telemetry="maybe")
    assert len(res["errors"]) == 1 and "agents.otel.app_telemetry" in res["errors"][0] and "maybe" in res["errors"][0]


def test_container_logs_flag_is_opt_in_and_accepts_string_booleans():
    assert _resolve(otel_container_logs="true")["otel_container_logs"] is True
    assert _resolve(otel_container_logs=True)["otel_container_logs"] is True
    assert _resolve(otel_container_logs="false")["otel_container_logs"] is False


def test_extra_lists_are_appended_and_exclude_lists_subtracted():
    res = _resolve(
        otel_extra_logs=["/opt/app/*.log", {"path": "/srv/x.log", "stream": "system_logs"}],
        otel_exclude_logs=["/var/log/cron*"],
        backup_extra_paths=["/home", "/data"],
        backup_exclude_paths=["/etc/cache", "*.tmp"],
        backup_pre_hooks=["pg_dump db > /var/backups/db.sql"],
        otel_docker_metrics="true",
    )
    assert res["errors"] == []
    paths = [(l["path"], l["stream"]) for l in res["otel_logs"]]
    assert ("/var/log/cron*", "system_logs") not in paths
    assert paths[-2:] == [("/opt/app/*.log", "app_logs"), ("/srv/x.log", "system_logs")]
    assert res["backup_paths"] == MANDATORY + ["/home", "/data"]
    assert res["backup_exclude_paths"] == ["/etc/cache", "*.tmp"]  # sub-paths of mandatory dirs stay allowed
    assert res["backup_pre_hooks"] == ["pg_dump db > /var/backups/db.sql"]
    assert res["otel_docker_metrics"] is True


@pytest.mark.parametrize("missing", sorted(REQUIRED))
@pytest.mark.parametrize("blank", [None, ""])
def test_missing_required_key_is_an_error_naming_key_and_path(missing, blank):
    res = _filter(dict(REQUIRED, **{missing: blank}), STANDARD, SECURITY, MANDATORY, "inventory/assets/h")
    assert len(res["errors"]) == 1 and missing in res["errors"][0] and "secrets/assets/<ns>/agents" in res["errors"][0]


def test_otelcol_only_keys_are_not_required_when_otel_is_disabled():
    kv = {k: v for k, v in REQUIRED.items() if k != "ingest_token"}
    assert _filter(kv, STANDARD, SECURITY, MANDATORY, "p", otel_enabled=False)["errors"] == []
    res = _filter(dict(kv, restic_password=""), STANDARD, SECURITY, MANDATORY, "p", otel_enabled=False)
    assert res["errors"] == ["필수 키 누락: restic_password (OpenBao secrets/assets/<ns>/agents)"]


def test_secrets_are_never_part_of_the_merged_result():
    res = _resolve()
    assert not any(v in json.dumps(res) for v in REQUIRED.values())
    assert not set(REQUIRED) & set(res)
    assert host_agents_secrets(dict(REQUIRED, extra="/x")) == REQUIRED


@pytest.mark.parametrize(
    "kv_key, entry, item",
    [
        ("otel_exclude_logs", "/var/log/secure", "/var/log/secure"),
        ("otel_exclude_logs", "/var/log/audit/audit.log", "/var/log/audit/audit.log"),
        ("backup_exclude_paths", "/etc", "/etc"),
        ("backup_exclude_paths", "/etc/", "/etc/"),
        ("backup_exclude_paths", "/etc/**", "/etc/**"),
        ("backup_exclude_paths", "/var/spool/cron", "/var/spool/cron"),
        ("backup_exclude_paths", "/usr/local", "/usr/local"),  # ancestor of a mandatory path
        ("backup_exclude_paths", "/", "/"),
        ("otel_exclude_logs", "/var/log/secure/", "/var/log/secure/"),
        ("otel_exclude_logs", "/var/log//secure", "/var/log//secure"),
        ("otel_exclude_logs", "/var/log/audit", "/var/log/audit"),  # parent dir of audit.log
        ("otel_exclude_logs", "/var/log/audit/*", "/var/log/audit/*"),
        ("otel_exclude_logs", "/var/log/sec*", "/var/log/sec*"),
    ],
)
def test_non_excludable_exclude_fails_naming_path_and_key(kv_key, entry, item):
    res = _resolve(**{kv_key: [entry]})
    assert len(res["errors"]) == 1
    assert _LABELS[kv_key] in res["errors"][0] and item in res["errors"][0] and "inventory/assets/h" in res["errors"][0]


@pytest.mark.parametrize(
    "kv",
    [
        {"otel_docker_metrics": "maybe"},
        {"otel_container_logs": "maybe"},
        {"otel_app_telemetry": "maybe"},
        {"otel_exclude_logs": "not-json"},
        {"otel_exclude_logs": {"a": 1}},
        {"otel_extra_logs": [{"path": "relative.log"}]},
        {"otel_extra_logs": [{"path": "/x", "stream": "backup_logs"}]},
        {"otel_extra_logs": [42]},
        {"backup_extra_paths": ["relative"]},
        {"backup_pre_hooks": [1]},
    ],
)
def test_malformed_optional_values_are_errors_not_silently_ignored(kv):
    assert _resolve(**kv)["errors"]


def test_non_security_glob_exclude_removes_matching_standard_logs():
    res = _resolve(otel_exclude_logs=["/var/log/mess*"])
    assert res["errors"] == []
    assert "/var/log/messages" not in [l["path"] for l in res["otel_logs"]]


@pytest.mark.parametrize("shared", [{}, {"a": ""}, None])
def test_empty_shared_secret_is_an_error(shared):
    res = _filter(dict(REQUIRED), STANDARD, SECURITY, MANDATORY, "p", {"rustfs": shared})
    assert res["errors"] == ["공유 설정 누락 또는 url 없음: inventory/services/rustfs"]


def test_a_glob_in_extra_paths_reaches_the_backup_sources_unexpanded():
    assert _resolve(backup_extra_paths=["/data/*/config"])["backup_paths"] == MANDATORY + ["/data/*/config"]


def test_json_encoded_string_lists_are_accepted():
    assert _resolve(backup_extra_paths='["/data"]')["backup_paths"] == MANDATORY + ["/data"]
