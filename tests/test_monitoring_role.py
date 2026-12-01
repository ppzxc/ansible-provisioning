"""monitoring 롤의 현대 경로: 정적 구조(태그·게이트·순서)와 이 머신에서 안전하게 돌릴 수 있는 단계(프로브, 입력 해석).

설치·설정·기동의 실제 효과(서비스 가동, 두 번째 실행 changed=0, --check)는 molecule/monitoring이 본다.
원본: infra-automation tests/test_host_agents.py(구조·프로브 태스크·MON-020).
"""

import re
import subprocess
from pathlib import Path

import pytest
import yaml
from test_host_agents_playbook import SECRETS, _clone_host, _inventory, run_entry

ROOT_DIR = Path(__file__).resolve().parent.parent
ROLE = ROOT_DIR / "collections" / "ansible_collections" / "ppzxc" / "provisioning" / "roles" / "monitoring"
ENTRY = ROOT_DIR / "playbooks" / "host_agents.yml"


def _flat(items):
    for t in items:
        yield t
        yield from _flat(t.get("block", []))


def _tasks(name):
    return list(_flat(yaml.safe_load((ROLE / "tasks" / name).read_text(encoding="utf-8"))))


def _name(t):
    return t.get("name", "")


def _blocks():
    return [t for t in yaml.safe_load((ROLE / "tasks" / "main.yml").read_text(encoding="utf-8")) if "block" in t]


@pytest.mark.spec("MON-006")
def test_every_otel_block_is_gated_by_enable_otelcol_and_the_modern_path():
    """Host Agents Backup Only 호스트는 otelcol 단계를 모두 건너뛴다(수집 토큰도 요구하지 않는다)."""
    blocks = _blocks()
    assert len(blocks) == 3
    for b in blocks:
        conds = b["when"]
        assert "enable_otelcol | bool" in conds and "host_agents_os_path == 'modern'" in conds


@pytest.mark.spec("MON-004-CONF")
def test_config_is_validated_by_the_new_binary_before_the_symlink_switches():
    names = [_name(t) for t in _flat(yaml.safe_load((ROLE / "tasks" / "main.yml").read_text(encoding="utf-8")))]
    order = {k: next(i for i, n in enumerate(names) if k in n) for k in ("MON-003", "MON-004-CONF", "MON-054")}
    assert order["MON-003"] < order["MON-004-CONF"] < order["MON-054"]
    conf = next(t for t in _tasks("main.yml") if "MON-004-CONF" in _name(t))["ansible.builtin.template"]["validate"]
    assert "host_agents_install_root" in conf and "host_agents_versions" in conf  # 새 버전 디렉터리의 바이너리
    assert "/usr/local/bin/otelcol-contrib" not in conf  # 옛 symlink가 아니다


@pytest.mark.spec("MON-054")
def test_the_shared_binary_tasks_are_called_through_the_agent_binary_role_with_the_restart_handler():
    main = _tasks("main.yml")
    for tag_id, tasks_from in (("MON-003", "deliver"), ("MON-054", "switch")):
        t = next(t for t in main if tag_id in _name(t))
        assert t["ansible.builtin.include_role"]["name"] == "ppzxc.provisioning.agent_binary"
        assert t["ansible.builtin.include_role"]["tasks_from"] == tasks_from
        assert t["ansible.builtin.include_role"]["apply"]["tags"] == ["agents_install", "otel"]
    assert next(t for t in main if "MON-054" in _name(t))["vars"]["_deliver_handler"] == "Restart otelcol-contrib"


@pytest.mark.spec("MON-003")
def test_the_service_address_pin_runs_after_input_resolution_and_before_any_install_or_config_task():
    names = [_name(t) for t in yaml.safe_load((ROLE / "tasks" / "main.yml").read_text(encoding="utf-8"))]
    idx = {k: next(i for i, n in enumerate(names) if k in n) for k in ("Resolve and validate", "Service Address Pin")}
    first_block = next(
        i for i, t in enumerate(yaml.safe_load((ROLE / "tasks" / "main.yml").read_text())) if "block" in t
    )
    assert idx["Resolve and validate"] < idx["Service Address Pin"] < first_block


def _list_tasks(*extra):
    res = subprocess.run(
        ["ansible-playbook", str(ENTRY), "-i", str(ROOT_DIR / "inventory" / "hosts.yml"), "-e", "target_hosts=host-a"]
        + ["--list-tasks", *extra],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ROOT_DIR,
        timeout=120,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    return res.stdout


@pytest.mark.spec("MON-004-CONF")
def test_tags_agents_config_rewrites_the_config_but_never_installs_the_binary():
    out = _list_tasks("--tags", "agents_config")
    for wanted in ("MON-004-CONF", "MON-065", "MON-020", "MON-036"):
        assert f"[{wanted}]" in out, wanted
    for install in ("MON-003", "MON-054", "MON-005]", "MON-006", "MON-001", "MON-002", "MON-011"):
        assert f"[{install}" not in out, install


@pytest.mark.spec("MON-003")
def test_tags_agents_install_installs_but_does_not_rewrite_the_config():
    out = _list_tasks("--tags", "agents_install")
    for wanted in ("MON-003", "MON-054", "MON-006", "MON-001"):
        assert f"[{wanted}]" in out, wanted
    assert "[MON-004-CONF]" not in out


@pytest.mark.spec("MON-065")
def test_secrets_env_task_is_private_and_undiffed():
    t = next(t for t in _tasks("main.yml") if "MON-065" in _name(t))
    tpl = t["ansible.builtin.template"]
    assert tpl["mode"] == "0600" and tpl["owner"] == "root" and t["no_log"] is True and t["diff"] is False
    assert t["notify"] == "Restart otelcol-contrib"


@pytest.mark.spec("MON-068")
def test_obsolete_rsyslog_container_rule_removal_notifies_rsyslog_and_only_removes_the_file():
    t = next(t for t in _tasks("main.yml") if "MON-068" in _name(t))
    assert t["ansible.builtin.file"]["state"] == "absent" and t["notify"] == "Restart rsyslog"
    handlers = [h["name"] for h in yaml.safe_load((ROLE / "handlers" / "main.yml").read_text())]
    assert {"Restart rsyslog", "Restart otelcol-contrib"} <= set(handlers)


@pytest.mark.spec("MON-021")
def test_probe_tasks_are_read_only_and_run_in_check_mode():
    by = {_name(t)[:9]: t for t in _tasks("probe.yml")}
    for key in ("[MON-021]", "[MON-023]"):
        assert by[key]["check_mode"] is False and by[key]["changed_when"] is False
    assert by["[MON-021]"]["become"] is False


# --- 이 머신에서 도는 단계 ----------------------------------------------------------------------------------------------


@pytest.fixture
def host(tmp_path, fake_openbao):
    _clone_host(fake_openbao, "host-n1")
    return fake_openbao


@pytest.mark.spec("MON-020")
def test_a_host_that_is_not_reachable_with_the_managed_account_fails_pointing_at_site_yml(tmp_path, host):
    res, out = run_entry(tmp_path, host, _inventory(tmp_path, ["host-n1"]), target="host-n1", ssh_rc=255)
    assert res.returncode != 0 and out == {}
    assert "site.yml" in res.stdout + res.stderr and "MON-020" in res.stdout + res.stderr


@pytest.mark.spec("MON-020")
def test_local_inventory_mode_trusts_the_inventory_connection_and_skips_the_provisioning_assert(tmp_path, host):
    inv = _inventory(tmp_path, ["host-n1"], source="local", local_docs={"host-n1": _local_docs()})
    res, out = run_entry(tmp_path, host, inv, target="host-n1")
    assert res.returncode == 0, res.stdout + res.stderr
    assert re.search(r"skipping: \[host-n1\]", _task_block(res.stdout, "MON-020"))


def _local_docs():
    return {
        "inventory/assets/+": {"description": "Fake host"},
        "secrets/assets/+/agents": SECRETS,
        "inventory/services/openobserve": {"url": "https://o2.example.test", "org": "fake-org"},
        "inventory/services/rustfs": {"url": "https://s3.example.test", "region": "fake-region-1"},
    }


def _task_block(stdout, spec_id):
    m = re.search(rf"TASK \[[^\n]*?\[{spec_id}\][^\n]*\n(.*?)(?=\nTASK \[|\nPLAY )", stdout, re.S)
    assert m, f"{spec_id} not run"
    return m.group(1)


@pytest.mark.spec("MON-022")
@pytest.mark.spec("MON-024")
@pytest.mark.spec("MON-036")
@pytest.mark.spec("MON-039")
def test_probe_sets_os_facts_and_resource_attributes_on_the_host(tmp_path, host):
    inv = _inventory(tmp_path, ["host-n1"], source="local", local_docs={"host-n1": _local_docs()})
    res, _ = run_entry(tmp_path, host, inv, target="host-n1", extra_vars={"deployment_environment": "staging"})
    assert res.returncode == 0, res.stdout + res.stderr
    for sid in ("MON-021", "MON-022", "MON-036", "MON-039"):
        assert "ok: [host-n1]" in _task_block(res.stdout, sid), sid


@pytest.mark.spec("MON-037")
def test_an_unknown_environment_fails_before_any_change(tmp_path, host):
    inv = _inventory(tmp_path, ["host-n1"], source="local", local_docs={"host-n1": _local_docs()})
    res, _ = run_entry(tmp_path, host, inv, target="host-n1", extra_vars={"deployment_environment": "prod"})
    assert res.returncode != 0 and "리소스 속성 검증 실패" in res.stdout + res.stderr


@pytest.mark.spec("MON-006")
def test_a_backup_only_host_skips_every_otelcol_task_and_needs_no_collection_token(tmp_path, host):
    no_token = {k: v for k, v in SECRETS.items() if k != "ingest_token"}
    docs = _local_docs()
    docs["secrets/assets/+/agents"] = no_token
    inv = _inventory(tmp_path, ["host-n1"], source="local", local_docs={"host-n1": docs})
    data = yaml.safe_load(inv.read_text())
    data["all"]["children"]["host_agents_backup_only"] = {"hosts": {"host-n1": {}}}
    inv.write_text(yaml.safe_dump(data))
    res, _ = run_entry(tmp_path, host, inv, target="host-n1", tags="all", extra_vars={"enable_backup": False})
    assert res.returncode == 0, res.stdout + res.stderr
    otel_ids = {
        m for t in _tasks("main.yml") if "block" not in t for m in re.findall(r"\[(MON-\d{3}(?:-[A-Z]+)?)\]", _name(t))
    }
    assert otel_ids >= {"MON-001", "MON-003", "MON-004-CONF", "MON-006"}
    for sid in sorted(otel_ids):
        assert "skipping: [host-n1]" in _task_block(res.stdout, sid), sid


# --- 태스크 단위 실행: 롤의 태스크 하나를 그대로 떼어 변수만 바꿔 돌린다 --------------------------------------------------


def _run_task(tmp_path, file, spec_id, task_vars):
    task = dict(next(t for t in _tasks(file) if _name(t).startswith(f"[{spec_id}]")))
    for key in ("when", "tags"):
        task.pop(key, None)
    play = [{"hosts": "localhost", "connection": "local", "gather_facts": False, "vars": task_vars, "tasks": [task]}]
    pb = tmp_path / "one.yml"
    pb.write_text(yaml.safe_dump(play))
    return subprocess.run(
        ["ansible-playbook", "-i", "localhost,", str(pb)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ROOT_DIR,
        timeout=120,
        check=False,
    )


@pytest.mark.spec("MON-060")
@pytest.mark.parametrize(
    "endpoint, ok",
    [
        ("https://o2.example.com:5080", True),
        ("http://192.0.2.10:5080", True),
        ("https://o2.example.com:5080/", False),
        ("o2.example.com:5080", False),
        ("", False),
    ],
)
def test_the_openobserve_endpoint_needs_a_scheme_and_no_trailing_slash(tmp_path, endpoint, ok):
    res = _run_task(tmp_path, "main.yml", "MON-060", {"o2_endpoint": endpoint, "inventory_hostname": "host-a"})
    assert (res.returncode == 0) is ok, res.stdout + res.stderr


@pytest.mark.spec("MON-027")
@pytest.mark.parametrize("stdout, ok", [("PYTHON3_PRESENT", True), ("PYTHON3_ABSENT", False)])
def test_python3_must_be_present_after_the_check_and_optional_install(tmp_path, stdout, ok):
    task_vars = {
        "host_agents_python3": {"stdout": stdout},
        "host_agents_python3_install": {"failed": stdout == "PYTHON3_ABSENT"},
        "inventory_hostname": "host-a",
    }
    res = _run_task(tmp_path, "probe.yml", "MON-027", task_vars)
    assert (res.returncode == 0) is ok, res.stdout + res.stderr


@pytest.mark.spec("MON-026")
def test_python3_is_installed_only_when_absent_on_modern_and_never_in_check_mode():
    when = next(t for t in _tasks("probe.yml") if _name(t).startswith("[MON-026]"))["when"]
    assert "'PYTHON3_ABSENT' in host_agents_python3.stdout" in when and "not ansible_check_mode" in when
    assert "host_agents_os_path == 'modern'" in when


@pytest.mark.spec("MON-023")
def test_the_python3_presence_check_runs_only_on_the_modern_path():
    t = next(t for t in _tasks("probe.yml") if _name(t).startswith("[MON-023]"))
    assert t["when"] == "host_agents_os_path == 'modern'"
    assert t["ansible.builtin.raw"].startswith("test -x /usr/bin/python3")


@pytest.mark.spec("MON-029")
def test_the_password_auth_exception_warning_is_only_for_unprovisioned_exception_hosts():
    task = next(t for t in _tasks("probe.yml") if _name(t).startswith("[MON-029]"))
    assert task["when"] == ["_pw_exception | bool", "not (_is_already_provisioned | default(false) | bool)"]
    assert "PASSWORD-AUTH-EXCEPTION" in task["ansible.builtin.debug"]["msg"]


@pytest.mark.spec("MON-005-SYSV")
def test_the_sysv_init_script_is_only_for_hosts_without_systemd():
    t = next(t for t in _tasks("main.yml") if "MON-005-SYSV" in _name(t))
    assert 'ansible_service_mgr != "systemd"' in t["when"] and t["notify"] == "Restart otelcol-contrib"
    unit = next(t for t in _tasks("main.yml") if _name(t).startswith("[MON-005]"))
    assert 'ansible_service_mgr == "systemd"' in unit["when"]


@pytest.mark.spec("MON-066")
def test_systemd_is_reloaded_only_when_the_unit_changed():
    t = next(t for t in _tasks("main.yml") if "MON-066" in _name(t))
    assert "otelcol_unit_created is changed" in t["when"] and t["ansible.builtin.systemd"]["daemon_reload"] is True
