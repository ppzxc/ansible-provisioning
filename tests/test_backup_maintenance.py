"""Repo Maintenance(BAK-070~BAK-090): 입력 해석·점검/미리 보기/정리·이벤트 계약.

순수 필터와 컨트롤러 경로 태스크를 본다. 실제 restic이 있으면 로컬 저장소 경계 테스트도 돈다.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest
import yaml
from _helpers import ROOT_DIR, load_tasks
from test_backup import ROLE, _run, _vars

MAINT = ROLE / "tasks" / "maintenance.yml"
ENTRY = ROOT_DIR / "playbooks" / "host_agents_maintenance.yml"
MAINT_TASKS = (
    "[BAK-088]",
    "[BAK-077]",
    "[BAK-085]",
    "[BAK-078]",
    "[BAK-079]",
    "[BAK-080]",
    "[BAK-089]",
    "[BAK-081]",
    "[BAK-082]",
    "[BAK-090]",
    "[BAK-083]",
)
needs_restic = pytest.mark.skipif(not shutil.which("restic"), reason="restic not installed")

from ansible_collections.ppzxc.provisioning.plugins.filter.backup_maintenance import (
    backup_maintenance_event,
    backup_maintenance_events,
    backup_maintenance_failed,
    backup_maintenance_mode,
    backup_maintenance_preview_counts,
    backup_maintenance_subset_due,
    backup_maintenance_subset_mode,
)


def _all_tasks():
    return load_tasks(MAINT)


def _mtask(prefix):
    return next(t for t in _all_tasks() if t.get("name", "").startswith(prefix))


def _maint_vars(**over):
    out = _vars(**over)
    out.update(yaml.safe_load((ROLE / "vars" / "main.yml").read_text(encoding="utf-8")))
    return out


# --- pure rules -------------------------------------------------------------------------------------------------------


@pytest.mark.spec("BAK-077")
@pytest.mark.parametrize(
    "date,expected",
    [
        ("2026-10-04", True),
        ("2026-10-11", False),
        ("2026-10-05", False),
        ("2026-11-01", True),
        ("2026-02-07", False),
        ("2026-02-01", True),
    ],
)
def test_monthly_read_subset_is_due_only_on_the_first_sunday(date, expected):
    assert backup_maintenance_subset_due(date) is expected


@pytest.mark.spec("BAK-077")
def test_subset_day_is_judged_in_the_schedule_timezone_not_utc():
    assert backup_maintenance_subset_due("2026-10-03T20:00:00+00:00") is True
    assert backup_maintenance_subset_due("2026-10-03T20:00:00+00:00", "auto", "UTC") is False


@pytest.mark.spec("BAK-077")
def test_read_subset_can_be_forced_or_skipped_and_rejects_unknown_modes():
    assert backup_maintenance_subset_due("2026-10-11", "always") is True
    assert backup_maintenance_subset_due("2026-10-04", "never") is False
    with pytest.raises(ValueError):
        backup_maintenance_subset_due("2026-10-04", "sometimes")
    assert backup_maintenance_subset_mode("AUTO") == "auto"
    with pytest.raises(ValueError):
        backup_maintenance_subset_mode("sometimes")


@pytest.mark.spec("BAK-088")
def test_maintenance_mode_accepts_full_check_preview_and_rejects_unknown_values():
    assert backup_maintenance_mode(None) == "full"
    assert backup_maintenance_mode("check") == "check"
    assert backup_maintenance_mode("PREVIEW") == "preview"
    with pytest.raises(ValueError):
        backup_maintenance_mode("prune-only")


@pytest.mark.spec("BAK-081")
@pytest.mark.spec("BAK-083")
def test_event_payload_matches_the_alert_contract():
    ok = backup_maintenance_event({"rc": 0, "delta": "0:01:05.123456", "stderr": ""}, "h1", "check")
    assert ok == {"job": "maintenance", "host": "h1", "command": "check", "success": True, "duration": 65, "error": ""}
    bad = backup_maintenance_event(
        {"rc": 1, "delta": "1 day, 0:00:02", "stderr": "Fatal: pack \x01 missing\n" + "x" * 900}, "h1", "forget"
    )
    assert set(bad) == {"job", "host", "command", "success", "duration", "error"}
    assert bad["success"] is False and bad["duration"] == 86402 and bad["command"] == "forget"
    assert 0 < len(bad["error"]) <= 500 and "\n" not in bad["error"] and "\x01" not in bad["error"]


@pytest.mark.spec("BAK-081")
@pytest.mark.spec("BAK-083")
def test_skipped_steps_emit_no_events_and_do_not_count_as_failures():
    steps = [
        {"command": "check", "result": {"rc": 0, "delta": "0:00:01"}},
        {"command": "check", "result": {"skipped": True}},
        {"command": "forget", "result": {"skipped": True}},
    ]
    assert [e["command"] for e in backup_maintenance_events(steps, "h1")] == ["check"]
    assert backup_maintenance_failed([s["result"] for s in steps]) is False
    assert backup_maintenance_failed([{"rc": 0}, {"rc": 2}]) is True


@pytest.mark.spec("BAK-089")
@pytest.mark.spec("BAK-090")
def test_preview_counts_sum_keep_and_remove_from_restic_json():
    payload = json.dumps([{"keep": [{"id": "a"}, {"id": "b"}], "remove": [{"id": "c"}]}])
    assert backup_maintenance_preview_counts(payload) == {"keep": 2, "remove": 1}
    assert backup_maintenance_preview_counts("") == {"keep": 0, "remove": 0}
    with pytest.raises(ValueError):
        backup_maintenance_preview_counts("not json")


@pytest.mark.spec("BAK-070")
def test_maintenance_uses_the_shared_pinned_version_table_and_controller_tasks():
    raw = MAINT.read_text(encoding="utf-8")
    assert "agent_binary/vars/main.yml" in raw
    assert "host_agents_versions['default'].restic" in raw and "host_agents_checksums.restic" in raw
    assert not re.search(r'"?\d+\.\d+\.\d+"?', re.sub(r"v\{\{.*?\}\}", "", raw).replace("0.0", ""))
    assert "--keep-daily={{ backup_retention_daily }}" in raw
    assert "roles/backup/vars/main.yml" not in raw


@pytest.mark.spec("BAK-073")
@pytest.mark.spec("BAK-086")
def test_controller_architecture_is_checked_against_the_pinned_release_matrix():
    detect = _mtask("[BAK-073]")
    check = _mtask("[BAK-086]")
    assert detect["ansible.builtin.command"] == "uname -m" and detect["changed_when"] is False
    assert "x86_64" in check["ansible.builtin.assert"]["that"] and "aarch64" in check["ansible.builtin.assert"]["that"]
    assert check["run_once"] is True


@pytest.mark.spec("BAK-074")
@pytest.mark.spec("BAK-084")
@pytest.mark.spec("BAK-075")
@pytest.mark.spec("BAK-076")
def test_restic_is_downloaded_with_sha256_and_decompressed_into_a_cache():
    resolve = _mtask("[BAK-074]")
    assert "_maint_restic_sha256" in str(resolve) and "host_agents_checksums.restic" in str(resolve)
    assert _mtask("[BAK-084]")["ansible.builtin.file"]["state"] == "directory"
    get_url = _mtask("[BAK-075]")["ansible.builtin.get_url"]
    assert get_url["checksum"] == "sha256:{{ _maint_restic_sha256 }}"
    decompress = _mtask("[BAK-076]")
    assert decompress["args"]["creates"] == "{{ _maint_restic_bin }}"


@pytest.mark.spec("BAK-078")
@pytest.mark.spec("BAK-079")
@pytest.mark.spec("BAK-080")
@pytest.mark.spec("BAK-089")
def test_repository_commands_use_argv_and_environment_and_gate_writes_on_successful_checks():
    assert _mtask("[BAK-078]")["ansible.builtin.command"]["argv"][-1] == "check"
    subset = _mtask("[BAK-079]")["ansible.builtin.command"]["argv"]
    assert any("--read-data-subset=" in str(a) for a in subset)
    forget = _mtask("[BAK-080]")
    assert "--prune" in forget["ansible.builtin.command"]["argv"]
    assert any("--retry-lock=" in str(a) for a in forget["ansible.builtin.command"]["argv"])
    assert "_maint_mode == 'full'" in str(forget["when"])
    preview = _mtask("[BAK-089]")
    assert "--dry-run" in preview["ansible.builtin.command"]["argv"]
    assert "--json" in preview["ansible.builtin.command"]["argv"]
    assert "--prune" not in preview["ansible.builtin.command"]["argv"]
    assert "_maint_mode == 'preview'" in str(preview["when"])


@pytest.mark.spec("BAK-085")
def test_restic_secrets_are_passed_only_through_environment_and_no_log():
    env_task = _mtask("[BAK-085]")
    assert "RESTIC_PASSWORD" in str(env_task) and "AWS_SECRET_ACCESS_KEY" in str(env_task)
    assert env_task["no_log"] is True
    for prefix in (
        "[BAK-087]",
        "[BAK-071]",
        "[BAK-072]",
        "[BAK-077]",
        "[BAK-085]",
        "[BAK-078]",
        "[BAK-079]",
        "[BAK-080]",
        "[BAK-089]",
        "[BAK-081]",
        "[BAK-082]",
    ):
        assert _mtask(prefix).get("no_log") is True, prefix


@pytest.mark.spec("BAK-088")
def test_wrong_mode_is_rejected_before_any_command_in_the_playbook_tasks(tmp_path):
    tasks = [t for t in _all_tasks() if t.get("name", "").startswith("[BAK-088]")]
    res = _run(tmp_path, tasks, _maint_vars(backup_maintenance_mode="prune"))
    assert res.returncode != 0 and "backup_maintenance_mode" in res.stdout + res.stderr
    res2 = _run(
        tmp_path, tasks, _maint_vars(backup_maintenance_mode="check", backup_maintenance_read_subset="sometimes")
    )
    assert res2.returncode != 0 and "backup_maintenance_read_subset" in res2.stdout + res2.stderr


@pytest.mark.spec("BAK-083")
def test_maintenance_playbook_is_runner_local_and_uses_one_role_entrypoint():
    (resolve, apply) = yaml.safe_load(ENTRY.read_text(encoding="utf-8"))
    assert resolve["hosts"] == "localhost" and resolve["connection"] == "local"
    assert apply["hosts"] == "repo_maintenance_targets" and apply["connection"] == "local"
    include = next(t for t in apply["tasks"] if "ansible.builtin.include_role" in t)
    assert include["ansible.builtin.include_role"] == {
        "name": "ppzxc.provisioning.backup",
        "tasks_from": "maintenance",
    }


# --- OpenBao inputs ---------------------------------------------------------------------------------------------------


def _maint_read_tasks():
    return [t for t in _all_tasks() if t.get("name", "").startswith(("[BAK-087]", "[BAK-071]", "[BAK-072]"))]


@pytest.mark.spec("BAK-071")
def test_maintenance_reads_only_declared_openbao_documents(tmp_path):
    from openbao_fake import FakeOpenBao

    with FakeOpenBao.with_schemas(token="tok") as bao:
        res = _run(
            tmp_path,
            _maint_read_tasks(),
            _maint_vars(inventory_hostname="host-a", _vault_token="tok"),
            extra_env={"VAULT_ADDR": bao.url},
        )
    assert res.returncode == 0, res.stdout + res.stderr
    assert bao.violations == []
    declared = yaml.safe_load((ROLE / "vars" / "main.yml").read_text(encoding="utf-8"))["backup_openbao_required"]
    assert sorted(f"{r.mount}/{r.doc}" for r in bao.reads()) == sorted(k.replace("+", "host-a") for k in declared)
    assert all(r.namespace == "infra" for r in bao.reads())


@pytest.mark.spec("BAK-071")
def test_maintenance_has_no_token_fallback_or_private_prefix_variables():
    raw = MAINT.read_text(encoding="utf-8")
    assert not re.search(r"(?<!_)vault_token", raw)
    for old in (
        "VAULT_TOKEN",
        "VAULT_NAMESPACE",
        "VAULT_MOUNT",
        "OPENBAO_",
        "host_agents_kv_fixture",
        "approle/login",
        "hosts/",
    ):
        assert old not in raw, old
    assert "lookup('ppzxc.provisioning.openbao_doc'" in raw


@pytest.mark.spec("BAK-072")
def test_maintenance_resolves_inputs_from_the_declared_structure(tmp_path):
    from openbao_fake import default_store

    store = default_store()
    dump = {
        "name": "Dump",
        "ansible.builtin.copy": {
            "content": "{{ {'o2_endpoint': o2_endpoint, 'o2_org': o2_org, 'rustfs_endpoint': rustfs_endpoint, "
            "'rustfs_region': rustfs_region, 'rustfs_bucket': rustfs_bucket, 'restic': _maint_restic_password, "
            "'access': _maint_access_key, 'secret': _maint_secret_key, "
            "'ingest': _maint_ingest_user ~ ':' ~ _maint_ingest_password} | to_json }}",
            "dest": str(tmp_path / "eff.json"),
        },
    }
    res = _run(
        tmp_path,
        _maint_read_tasks() + [dump],
        _maint_vars(inventory_hostname="host-a", _vault_token="tk", openbao_fixture=store),
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert json.loads((tmp_path / "eff.json").read_text()) == {
        "o2_endpoint": "https://o2.example.test",
        "o2_org": "fake-org",
        "rustfs_endpoint": "https://s3.example.test",
        "rustfs_region": "fake-region-1",
        "rustfs_bucket": "backup-prod-host-a",
        "restic": "fake-restic-0006",
        "access": "fake-access-0015",
        "secret": "fake-secret-0016",
        "ingest": "fake-ingest:fake-pw-0014",
    }


@pytest.mark.spec("BAK-072")
def test_missing_secret_fails_with_the_key_name_only_and_never_the_value(tmp_path):
    from openbao_fake import default_store

    store = default_store()
    store["secrets/assets/host-a/agents"] = {"rustfs_access_key": "a", "rustfs_secret_key": "b"}
    res = _run(
        tmp_path,
        _maint_read_tasks(),
        _maint_vars(inventory_hostname="host-a", _vault_token="tk", openbao_fixture=store),
    )
    out = res.stdout + res.stderr
    assert res.returncode != 0 and "restic_password" in out
    assert "fake-restic-0006" not in out and "fake-access-0015" not in out


@pytest.mark.spec("BAK-072")
def test_maintenance_takes_host_bucket_and_bad_bucket_is_rejected(tmp_path):
    from openbao_fake import default_store

    store = default_store()
    store["inventory/assets/host-a"] = dict(
        store["inventory/assets/host-a"], agents={"backup": {"bucket": "backup-prod-oldname"}}
    )
    store["inventory/services/rustfs"] = dict(store["inventory/services/rustfs"], ca_file="/etc/pki/fake-ca.pem")
    dump = {
        "name": "Dump",
        "ansible.builtin.copy": {
            "content": "{{ {'bucket': rustfs_bucket, 'ca': backup_maintenance_ca_file} | to_json }}",
            "dest": str(tmp_path / "eff.json"),
        },
    }
    res = _run(
        tmp_path,
        _maint_read_tasks() + [dump],
        _maint_vars(inventory_hostname="host-a", _vault_token="tk", openbao_fixture=store),
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert json.loads((tmp_path / "eff.json").read_text()) == {
        "bucket": "backup-prod-oldname",
        "ca": "/etc/pki/fake-ca.pem",
    }
    bad = default_store()
    bad["inventory/assets/host-a"] = dict(bad["inventory/assets/host-a"], agents={"backup": {"bucket": "Bad/Bucket"}})
    res_bad = _run(
        tmp_path,
        _maint_read_tasks(),
        _maint_vars(inventory_hostname="host-a", _vault_token="tk", openbao_fixture=bad),
    )
    assert res_bad.returncode != 0 and "rustfs_bucket(S3 이름 규칙 위반: Bad/Bucket)" in res_bad.stdout + res_bad.stderr


# --- playbook boundary (real local restic) ---------------------------------------------------------------------------


class _Collector(BaseHTTPRequestHandler):
    posts: ClassVar[list] = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).posts.append((self.path, self.headers["Authorization"], json.loads(body)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


@pytest.fixture
def collector():
    handler = type("H", (_Collector,), {"posts": []})
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, handler.posts
    server.shutdown()


def _maint_tasks():
    return [t for t in _all_tasks() if t.get("name", "").startswith(MAINT_TASKS)]


def _restic_repo(tmp_path):
    env = dict(os.environ, RESTIC_REPOSITORY=str(tmp_path / "repo"), RESTIC_PASSWORD="pw")
    src = tmp_path / "src"
    src.mkdir()
    (src / "f").write_text("data")
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)
    for day in ("2025-01-01", "2025-03-01"):
        subprocess.run(
            ["restic", "backup", "--time", f"{day} 03:00:00", str(src)],
            env=env,
            check=True,
            capture_output=True,
        )
    return env


def _maintain(tmp_path, server, **over):
    vars_ = _maint_vars(
        _maint_restic_bin=shutil.which("restic"),
        _maint_restic_password="pw",
        _maint_access_key="ak",
        _maint_secret_key="sk",
        _maint_ingest_user="u",
        _maint_ingest_password="tok",
        rustfs_region="",
        backup_maintenance_ca_file="",
        backup_maintenance_repository=str(tmp_path / "repo"),
        o2_endpoint=f"http://127.0.0.1:{server.server_port}",
        o2_org="default",
        backup_inventory_validate_certs=False,
    )
    vars_.update(over)
    return _run(tmp_path, _maint_tasks(), vars_)


def _snapshots(env):
    return json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True).stdout)


@needs_restic
@pytest.mark.spec("BAK-080")
@pytest.mark.spec("BAK-082")
def test_healthy_repo_is_checked_then_pruned_and_reported(tmp_path, collector):
    server, posts = collector
    env = _restic_repo(tmp_path)
    res = _maintain(
        tmp_path,
        server,
        backup_maintenance_read_subset="never",
        backup_retention_daily=1,
        backup_retention_weekly=1,
        backup_retention_monthly=1,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    ((path, auth, events),) = posts
    assert path == "/api/default/backup_logs/_json"
    assert base64.b64decode(auth.split()[1]).decode() == "u:tok"
    assert [(e["command"], e["success"], e["job"], e["host"]) for e in events] == [
        ("check", True, "maintenance", "h1"),
        ("forget", True, "maintenance", "h1"),
    ]
    assert len(_snapshots(env)) == 1


@needs_restic
@pytest.mark.spec("BAK-078")
@pytest.mark.spec("BAK-083")
def test_failed_check_prevents_prune_and_fails_the_host(tmp_path, collector):
    server, posts = collector
    env = _restic_repo(tmp_path)
    for pack in (tmp_path / "repo" / "data").rglob("*"):
        if pack.is_file():
            pack.unlink()
    res = _maintain(tmp_path, server, backup_maintenance_read_subset="never")
    assert res.returncode != 0
    ((_, _, events),) = posts
    assert [(e["command"], e["success"]) for e in events] == [("check", False)]
    assert events[0]["error"] and len(events[0]["error"]) <= 500
    assert len(_snapshots(env)) == 2


@needs_restic
@pytest.mark.spec("BAK-079")
def test_monthly_run_adds_the_read_subset_check_before_prune(tmp_path, collector):
    server, posts = collector
    _restic_repo(tmp_path)
    res = _maintain(tmp_path, server, backup_maintenance_read_subset="always")
    assert res.returncode == 0, res.stdout + res.stderr
    ((_, _, events),) = posts
    assert [e["command"] for e in events] == ["check", "check", "forget"]


@needs_restic
@pytest.mark.spec("BAK-088")
@pytest.mark.spec("BAK-090")
def test_check_only_mode_changes_nothing_and_only_emits_check_events(tmp_path, collector):
    server, posts = collector
    env = _restic_repo(tmp_path)
    res = _maintain(tmp_path, server, backup_maintenance_read_subset="never", backup_maintenance_mode="check")
    assert res.returncode == 0, res.stdout + res.stderr
    ((_, _, events),) = posts
    assert [e["command"] for e in events] == ["check"]
    assert len(_snapshots(env)) == 2


@needs_restic
@pytest.mark.spec("BAK-089")
@pytest.mark.spec("BAK-090")
def test_preview_mode_reports_counts_without_changing_the_repository(tmp_path, collector):
    server, posts = collector
    env = _restic_repo(tmp_path)
    res = _maintain(
        tmp_path,
        server,
        backup_maintenance_read_subset="never",
        backup_maintenance_mode="preview",
        backup_retention_daily=1,
        backup_retention_weekly=1,
        backup_retention_monthly=1,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    ((_, _, events),) = posts
    assert [e["command"] for e in events] == ["check"]
    assert "미리 보기" in res.stdout and "지울 스냅샷 1개" in res.stdout and "남길 스냅샷 1개" in res.stdout
    assert len(_snapshots(env)) == 2


@needs_restic
@pytest.mark.spec("BAK-083")
def test_event_delivery_failure_fails_the_run(tmp_path):
    class _Fail(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(500)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), _Fail)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        _restic_repo(tmp_path)
        res = _maintain(tmp_path, srv, backup_maintenance_read_subset="never", backup_maintenance_mode="check")
    finally:
        srv.shutdown()
    assert res.returncode != 0


@pytest.mark.spec("BAK-087")
def test_maintenance_playbook_logs_in_once_for_all_hosts(tmp_path):
    import openbao_fake as fake

    docs = fake.default_store()
    with fake.FakeOpenBao.with_schemas(docs, approle=True) as bao:
        (tmp_path / "inv.yml").write_text(
            yaml.safe_dump(
                {
                    "all": {
                        "vars": {"host_agents_openbao": {}},
                        "children": {"servers": {"hosts": {"ns0002": {}, "ns0003": {}}}},
                    }
                }
            )
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith(("VAULT_", "OPENBAO_"))}
        env.update(VAULT_ADDR=bao.url, VAULT_ROLE_ID="rid", VAULT_SECRET_ID="sid")
        res = subprocess.run(
            ["ansible-playbook", "-i", str(tmp_path / "inv.yml"), str(ENTRY), "-e", "target_hosts=all"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            cwd=ROOT_DIR,
            timeout=300,
            env=env,
        )
    out = res.stdout + res.stderr
    assert res.returncode != 0
    assert [r.path for r in bao.logins()] == ["/v1/auth/approle/login"], out
    assert bao.reads() and all(r.token == fake.APPROLE_TOKEN for r in bao.reads())
    assert bao.violations == []
    assert "secrets/assets/ns0002/agents" in out or "assets/ns0002" in out
    assert "ns0003" in out


@pytest.mark.spec("BAK-087")
def test_maintenance_targets_come_from_openbao_when_the_inventory_is_empty(tmp_path):
    from openbao_fake import FakeOpenBao

    (tmp_path / "inv.yml").write_text(yaml.safe_dump({"all": {"hosts": {}}}))
    with FakeOpenBao.with_schemas(approle=True) as bao:
        for name, enabled in (("ns0002", True), ("ns0003", False)):
            bao.set("inventory", f"assets/{name}", {"description": "Fake", "host_agents": {"enabled": enabled}})
        env = {k: v for k, v in os.environ.items() if not k.startswith(("VAULT_", "OPENBAO_"))}
        env.update(VAULT_ADDR=bao.url, VAULT_ROLE_ID="rid", VAULT_SECRET_ID="sid")
        res = subprocess.run(
            ["ansible-playbook", "-i", str(tmp_path / "inv.yml"), str(ENTRY)],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            cwd=ROOT_DIR,
            timeout=300,
            env=env,
        )
    out = res.stdout + res.stderr
    # 비밀 문서가 없어 실행은 실패한다. 여기서는 대상만 본다: 켠 호스트의 비밀만 읽으려 한다.
    secrets = {r.doc for r in bao.requests if r.mount == "secrets" and (r.doc or "").startswith("assets/")}
    assert secrets == {"assets/ns0002/agents"}, out
