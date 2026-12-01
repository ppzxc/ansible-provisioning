"""서버 도달성(tcp_check) 대상 해석: 필터 규칙(MON-229)과 태스크(MON-227~229). 원본: infra-automation tests/test_host_agents.py.

렌더링 쪽 시험(검사 호스트에만 수신기가 붙는다)은 test_app_telemetry.py와 골든(test_otelcol_golden.py)이 본다.
"""

import json
import os
import re
import subprocess

import pytest
import yaml
from _helpers import ROLES, ROOT_DIR
from ansible.errors import AnsibleFilterError
from ansible_collections.ppzxc.provisioning.plugins.filter.host_agents import FilterModule
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_roster import resolve_roster

host_agents_tcpcheck_targets = FilterModule().filters()["host_agents_tcpcheck_targets"]

ROLE = ROLES / "monitoring"


@pytest.mark.spec("MON-229")
def test_tcpcheck_targets_come_from_the_ssh_endpoint_in_roster_order():
    docs = {
        "host-a": {"ssh": {"protocol": "ssh", "address": "192.0.2.1", "port": 22}},
        "host-b": {
            "ssh": {"protocol": "ssh", "address": "192.0.2.2", "port": 8487},
            "telnet": {"address": "x", "port": 23},
        },
    }
    assert host_agents_tcpcheck_targets(["host-b", "host-a"], docs) == ["192.0.2.2:8487", "192.0.2.1:22"]


@pytest.mark.spec("MON-229")
def test_tcpcheck_targets_fail_naming_the_assets_without_an_ssh_endpoint_instead_of_guessing():
    docs = {
        "host-a": {"ssh": {"protocol": "ssh", "address": "192.0.2.1", "port": 22}},
        "host-b": {"https": {"address": "h", "port": 443}},
    }
    with pytest.raises(AnsibleFilterError) as err:
        host_agents_tcpcheck_targets(["host-a", "host-b", "host-c"], docs)
    assert "host-b" in str(err.value) and "host-c" in str(err.value) and "host-a" not in str(err.value)
    bad = {"host-d": {"ssh": {"protocol": "ssh", "address": "192.0.2.4", "port": "ssh"}}}
    with pytest.raises(AnsibleFilterError, match="host-d"):
        host_agents_tcpcheck_targets(["host-d"], bad)


@pytest.mark.spec("MON-229")
def test_skip_unregistered_drops_hosts_without_an_endpoint_document_with_a_warning(capsys):
    docs = {"host-a": {"ssh": {"address": "192.0.2.1", "port": 22}}, "host-b": {}}
    out = host_agents_tcpcheck_targets(["host-a", "host-b"], docs, skip_unregistered=True)
    assert out == ["192.0.2.1:22"]
    assert "host-b" in capsys.readouterr().err


# --- 태스크: 실행 범위와 무관하게 OpenBao에서 읽는다 -----------------------------------------------------------------


@pytest.fixture
def bao(fake_openbao):
    f = fake_openbao
    for name, address, port in (("svc-std", "192.0.2.10", 22), ("svc-odd", "192.0.2.11", 8487)):
        f.set(
            "inventory",
            f"assets/{name}/endpoints",
            {"ssh": {"protocol": "ssh", "address": address, "port": port, "credential": "admin01"}},
        )
    f.deny("inventory", "assets/svc-denied/endpoints")
    return f


def _run_tasks(tmp_path, fake, servers, checker="chk", excluded=(), others=(), excluded_group=None, extra_groups=None):
    role_vars = {}
    for f in ("defaults", "vars"):
        role_vars.update(yaml.safe_load((ROLE / f / "main.yml").read_text(encoding="utf-8")))
    # 로스터는 진입점 Play 0이 add_host로 넣는 값이다(HAG-006): 같은 입력(servers·제외 그룹·변수)으로 해석기를 돌려 같은 값을 준다.
    roster = resolve_roster(
        servers,
        {},
        servers=servers,
        excluded=(extra_groups or {}).get("host_agents_excluded", ()),
        tcpcheck_excluded=excluded_group or (),
        env_tcpcheck_excluded=excluded,
    )["hosts"]
    role_vars.update(
        {
            "host_agents_o2_health_checker": checker,
            "otel_tcpcheck_roster": sorted(n for n, h in roster.items() if h["enabled"] and h["tcpcheck"]),
        }
    )
    tasks = [
        {"ansible.builtin.import_tasks": str(ROLE / "tasks" / "tcpcheck_targets.yml")},
        {
            "name": "Dump targets",
            "ansible.builtin.copy": {
                "content": "{{ (otel_tcpcheck_targets | default(None)) | to_json }}",
                "dest": f"{tmp_path}/targets-{{{{ inventory_hostname }}}}.json",
                "mode": "0600",
            },
            "check_mode": False,
        },
    ]
    (tmp_path / "play.yml").write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "all:!servers",
                    "gather_facts": False,
                    "connection": "local",
                    "become": False,
                    "vars": role_vars,
                    "tasks": tasks,
                }
            ]
        )
    )
    hosts = [checker, *others, *servers]
    inv = {
        "all": {
            "hosts": {h: {} for h in hosts},
            "children": {"servers": {"hosts": {h: {} for h in servers}}},
        }
    }
    if excluded_group is not None:
        inv["all"]["children"]["tcpcheck_excluded"] = {"hosts": {h: {} for h in excluded_group}}
    for group, members in (extra_groups or {}).items():
        inv["all"]["children"][group] = {"hosts": {h: {} for h in members}}
    (tmp_path / "inv.yml").write_text(yaml.safe_dump(inv))
    res = subprocess.run(
        ["ansible-playbook", "-i", str(tmp_path / "inv.yml"), str(tmp_path / "play.yml")],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=180,
        cwd=ROOT_DIR,
        env=dict(
            os.environ,
            VAULT_ADDR=fake.url,
            VAULT_ROLE_ID="fake-role",
            VAULT_SECRET_ID="fake-secret",
            ANSIBLE_NOCOLOR="1",
        ),
        check=False,
    )
    out = {
        h: json.loads((tmp_path / f"targets-{h}.json").read_text())
        for h in hosts
        if (tmp_path / f"targets-{h}.json").exists()
    }
    return res, out


def _text(res):
    return res.stdout + res.stderr


@pytest.mark.spec("MON-227")
def test_checker_resolves_every_server_endpoint_from_openbao_regardless_of_the_run_scope(tmp_path, bao):
    # 인벤토리에는 포트가 없다(실제 값은 OpenBao에만 있다): 부분 실행에서도 비표준 포트가 맞아야 한다
    res, out = _run_tasks(tmp_path, bao, ["svc-std", "svc-odd"])
    assert res.returncode == 0, _text(res)
    assert out["chk"] == ["192.0.2.11:8487", "192.0.2.10:22"]  # 로스터는 호스트명 정렬(svc-odd, svc-std)
    declared = yaml.safe_load((ROLE / "vars" / "main.yml").read_text(encoding="utf-8"))["monitoring_openbao_required"]
    undeclared = [
        (r.mount, r.doc)
        for r in bao.reads()
        if r.mount and not any(re.fullmatch(p.replace("+", "[^/]+"), f"{r.mount}/{r.doc}") for p in declared)
    ]
    assert undeclared == []


@pytest.mark.spec("MON-229")
def test_excluded_servers_are_not_probed(tmp_path, bao):
    res, out = _run_tasks(tmp_path, bao, ["svc-std", "svc-odd"], excluded=["svc-odd"])
    assert res.returncode == 0, _text(res)
    assert out["chk"] == ["192.0.2.10:22"]


@pytest.mark.spec("MON-229")
def test_group_and_variable_exclusions_are_combined(tmp_path, bao):
    res, out = _run_tasks(
        tmp_path, bao, ["svc-std", "svc-odd", "svc-none"], excluded=["svc-odd"], excluded_group=["svc-std", "svc-none"]
    )
    assert res.returncode == 0, _text(res)
    assert out["chk"] == []


@pytest.mark.spec("MON-229")
def test_a_non_checker_host_gets_no_targets(tmp_path, bao):
    res, out = _run_tasks(tmp_path, bao, ["svc-std"], others=["not-the-checker"])
    assert res.returncode == 0, _text(res)
    assert out["chk"] == ["192.0.2.10:22"] and out["not-the-checker"] is None


@pytest.mark.spec("MON-228")
def test_an_openbao_error_fails_the_checker_instead_of_silently_guessing_port_22(tmp_path, bao):
    res, out = _run_tasks(tmp_path, bao, ["svc-std", "svc-denied"])
    assert res.returncode != 0 and out == {}
    assert "svc-denied" in _text(res) and "403" in _text(res)


@pytest.mark.spec("MON-229")
def test_a_server_whose_endpoint_document_does_not_exist_yet_is_skipped_with_a_warning_not_guessed(tmp_path, bao):
    res, out = _run_tasks(tmp_path, bao, ["svc-std", "svc-noep"])
    assert res.returncode == 0, _text(res)
    assert out["chk"] == ["192.0.2.10:22"]  # 호스트명:22로 짐작하지 않는다
    assert "svc-noep" in _text(res) and "뺐습니다" in _text(res)


@pytest.mark.spec("MON-227")
def test_servers_of_the_host_agents_excluded_group_are_not_even_read(tmp_path, bao):
    res, out = _run_tasks(tmp_path, bao, ["svc-std", "svc-noep"], extra_groups={"host_agents_excluded": ["svc-noep"]})
    assert res.returncode == 0, _text(res)
    assert out["chk"] == ["192.0.2.10:22"] and "svc-noep" not in _text(res)
    assert "assets/svc-noep/endpoints" not in {r.doc for r in bao.reads()}


@pytest.mark.spec("MON-229")
def test_a_document_with_endpoints_but_no_ssh_endpoint_still_fails_the_checker(tmp_path, bao):
    bao.set(
        "inventory",
        "assets/svc-noep/endpoints",
        {"https": {"protocol": "https", "address": "192.0.2.9", "port": 443, "credential": "api"}},
    )
    res, out = _run_tasks(tmp_path, bao, ["svc-std", "svc-noep"])
    assert res.returncode != 0 and out == {} and "svc-noep" in _text(res)
