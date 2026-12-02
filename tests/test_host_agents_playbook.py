"""Host Agents 진입점(playbooks/host_agents.yml): 대상 규칙, 접속 해석·입력 해석이 먼저, 임시 키 정리.

실제 playbook을 `ansible-playbook`으로 돌린다. OpenBao는 공용 가짜 서버이고 `ssh`는 PATH 앞에 둔 스텁이다. 인벤토리는
가명(host-*, RFC 5737)이다. 단언은 외부에서 보이는 결과(어느 호스트가 돌았나, 어떤 문서를 읽었나, 실패 메시지, 남은 파일)만 본다.
"""

import copy
import glob
import os
import re

import pytest
import yaml
from _entry_harness import SECRETS, clone_host, entry_inventory, run_entry

KEY_GLOB = "*_bao_*_key*"

SERVICES = {
    "inventory/services/openobserve": {"url": "https://o2.example.test", "org": "fake-org"},
    "inventory/services/rustfs": {"url": "https://s3.example.test", "region": "fake-region-1"},
}


def recap_hosts(res):
    """PLAY RECAP에 오른 호스트(play 0이 도는 localhost 제외)."""
    recap = res.stdout.split("PLAY RECAP", 1)[1]
    return {m.group(1) for m in re.finditer(r"^(\S+)\s*:\s+ok=", recap, re.M)} - {"localhost"}


def leftover_keys(tmp_path):
    return glob.glob(str(tmp_path / "tmp" / KEY_GLOB))


@pytest.fixture
def servers(fake_openbao):
    for h in ("host-n1", "host-n2", "host-n3", "host-lb1", "host-n4"):
        clone_host(fake_openbao, h)
    return fake_openbao


# --- 대상 규칙 -------------------------------------------------------------------------------------------------------


@pytest.mark.spec("HAG-001")
@pytest.mark.parametrize(
    "target", ["host-n1,host-n2,host-n3,host-lb1", "host-n1, host-n2 , host-n3,host-lb1", "servers"]
)
def test_targets_are_target_hosts_within_servers_minus_the_excluded_even_for_comma_lists(tmp_path, servers, target):
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2", "host-n3"], excluded=["host-n2"], others=["host-lb1"])
    res, out = run_entry(tmp_path, servers, inv, target=target)
    assert res.returncode == 0, res.stdout + res.stderr
    assert recap_hosts(res) == {"host-n1", "host-n3"}
    assert set(out) == {"host-n1", "host-n3"}
    # 제외·servers 밖 호스트는 대상 해석(Asset 문서 하나)에서만 읽는다: 접속 해석·입력 해석은 그 호스트의 Endpoint·Credential·비밀을 읽지 않는다.
    read_docs = {r.doc for r in servers.reads() if r.doc}
    assert not {d for d in read_docs if ("host-n2" in d or "host-lb1" in d) and d.count("/") > 1}, read_docs


@pytest.mark.spec("HAG-002")
def test_target_hosts_is_required_and_nothing_is_read_or_changed_without_it(tmp_path, servers):
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2"])
    res, out = run_entry(tmp_path, servers, inv, target=None)
    assert res.returncode != 0 and "target_hosts" in res.stdout + res.stderr
    assert servers.requests == [] and out == {}


@pytest.mark.spec("HAG-003")
def test_hosts_run_one_quarter_at_a_time_so_a_failing_first_batch_stops_the_rest(tmp_path, servers):
    """4대를 25%씩(1대) 돈다: 첫 호스트의 입력 검증이 실패하면 나머지 배치는 시작도 하지 않는다."""
    clone_host(servers, "host-n1", secrets={k: v for k, v in SECRETS.items() if k != "restic_password"})
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2", "host-n3", "host-n4"])
    res, out = run_entry(tmp_path, servers, inv, target="servers")
    assert res.returncode != 0 and out == {}
    agents_reads = [r.doc for r in servers.reads() if r.doc and r.doc.endswith("/agents")]
    assert agents_reads == ["assets/host-n1/agents"], agents_reads


# --- 대상 해석: OpenBao Asset 문서의 host_agents (HAG-005~009) ------------------------------------------------------------


@pytest.mark.spec("HAG-005")
def test_an_openbao_only_host_with_enabled_true_is_a_target_and_enabled_false_beats_the_inventory(tmp_path, servers):
    clone_host(servers, "host-o1", host_agents={"enabled": True})  # 인벤토리에 없다
    clone_host(servers, "host-n3", host_agents={"enabled": False})  # 인벤토리는 servers다
    inv = entry_inventory(tmp_path, ["host-n1", "host-n3"])
    res, out = run_entry(tmp_path, servers, inv, target="all")
    assert res.returncode == 0, res.stdout + res.stderr
    assert recap_hosts(res) == {
        "host-n1",
        "host-o1",
    }  # host-n1은 객체가 없어 인벤토리 규칙, host-o1은 OpenBao, host-n3은 제외
    assert set(out) == {"host-n1", "host-o1"}
    assert not [
        r.doc for r in servers.reads() if r.doc and r.doc.startswith("assets/host-n3/") and r.doc != "assets/host-n3"
    ]


@pytest.mark.spec("HAG-006")
def test_the_extra_variable_roster_beats_openbao_and_the_inventory(tmp_path, servers):
    clone_host(servers, "host-n2", host_agents={"enabled": False})
    clone_host(servers, "host-n3", host_agents={"enabled": True})
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2", "host-n3"], excluded=["host-n1"])
    env = {"host-n2": {"enabled": True}, "host-n3": {"enabled": False}}
    res, out = run_entry(tmp_path, servers, inv, target="servers", extra_vars={"host_agents_roster": env})
    assert res.returncode == 0, res.stdout + res.stderr
    assert set(out) == {
        "host-n2"
    }  # host-n1은 인벤토리 제외(문서 없음), host-n2는 env가 OpenBao를 이김, host-n3은 env가 끈다


@pytest.mark.spec("HAG-006")
def test_the_tcpcheck_roster_reaches_every_target_with_the_same_precedence(tmp_path, servers):
    clone_host(servers, "host-n1", host_agents={"enabled": True, "tcpcheck": False})
    clone_host(servers, "host-n2", host_agents={"enabled": True})
    clone_host(servers, "host-n3", host_agents={"enabled": False})
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2", "host-n3", "host-n4"])
    res, out = run_entry(
        tmp_path, servers, inv, target="host-n1,host-n2", extra_vars={"host_agents_tcpcheck_excluded": ["host-n4"]}
    )
    assert res.returncode == 0, res.stdout + res.stderr
    # 로스터는 실행 범위(target_hosts)와 무관하다: 전체에서 enabled이면서 tcpcheck인 호스트(host-n1은 tcpcheck:false, host-n3은 꺼짐, host-n4는 env)
    assert out["host-n1"]["tcpcheck_roster"] == ["host-n2"] == out["host-n2"]["tcpcheck_roster"]


@pytest.mark.spec("HAG-012")
def test_the_resolved_checker_reaches_every_target_even_when_the_checker_is_not_a_target(tmp_path, servers):
    clone_host(servers, "host-n3", host_agents={"enabled": True, "o2_health_checker": True})
    clone_host(servers, "host-n2", host_agents={"enabled": True, "o2_health_checker": False})
    # 인벤토리 변수는 host-n2지만 OpenBao가 이긴다. 검사 호스트(host-n3)는 이번 실행 대상이 아니다.
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2", "host-n3"], checker="host-n2")
    res, out = run_entry(tmp_path, servers, inv, target="host-n1,host-n2")
    assert res.returncode == 0, res.stdout + res.stderr
    assert set(out) == {"host-n1", "host-n2"}
    assert out["host-n1"]["o2_health_checker"] == "host-n3" == out["host-n2"]["o2_health_checker"]


@pytest.mark.spec("HAG-012")
def test_two_checkers_fail_before_any_host_is_touched(tmp_path, servers):
    clone_host(servers, "host-n1", host_agents={"enabled": True, "o2_health_checker": True})
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2"])
    env = {"host-n2": {"o2_health_checker": True}}
    res, out = run_entry(tmp_path, servers, inv, target="servers", extra_vars={"host_agents_roster": env})
    text = res.stdout + res.stderr
    assert res.returncode != 0 and out == {}
    assert "host-n1" in text and "host-n2" in text and "o2_health_checker" in text
    assert not (tmp_path / "ssh.log").exists()


@pytest.mark.spec("HAG-012")
@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, "host-n1"),
        ({"host-n1": {"o2_health_checker": False}, "host-x": {"enabled": True, "o2_health_checker": True}}, "host-x"),
    ],
)
def test_local_mode_resolves_the_checker_from_env_then_the_inventory(tmp_path, fake_openbao, env, expected):
    clone_host(fake_openbao, "host-n1")
    docs = {"host-n1": _local_docs()}
    inv = entry_inventory(tmp_path, ["host-n1"], source="local", local_docs=docs, checker="host-n1")
    res, out = run_entry(tmp_path, fake_openbao, inv, target="servers", extra_vars={"host_agents_roster": env})
    assert res.returncode == 0, res.stdout + res.stderr
    assert out["host-n1"]["o2_health_checker"] == expected and fake_openbao.requests == []


@pytest.mark.spec("HAG-009")
def test_no_selected_host_fails_before_any_host_is_touched(tmp_path, servers):
    clone_host(servers, "host-n2", host_agents={"enabled": False})
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2"], excluded=["host-n1"])
    res, out = run_entry(tmp_path, servers, inv, target="host-n1,host-n2,host-nx")
    text = res.stdout + res.stderr
    assert res.returncode != 0 and "HAG-009" in text and out == {}
    assert "host-nx" in text  # 건너뛴 호스트를 이름으로 알려 준다
    assert not (tmp_path / "ssh.log").exists()


@pytest.mark.spec("HAG-005")
def test_openbao_mode_is_recognised_when_host_agents_openbao_is_set_on_hosts_not_on_all(tmp_path, servers):
    """운영 인벤토리가 host_agents_openbao를 all이 아니라 호스트·그룹 변수로 둬도 대상 해석(localhost)이 OpenBao를 읽는다."""
    clone_host(servers, "host-n2", host_agents={"enabled": False})
    clone_host(servers, "host-o1", host_agents={"enabled": True})  # 인벤토리에 없다
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2"])
    data = yaml.safe_load(inv.read_text())
    data["all"]["vars"].pop("host_agents_openbao")
    data["all"]["children"]["servers"]["vars"] = {"host_agents_openbao": {}}
    inv.write_text(yaml.safe_dump(data))
    res, out = run_entry(tmp_path, servers, inv, target="all")
    assert res.returncode == 0, res.stdout + res.stderr
    assert set(out) == {"host-n1", "host-o1"}  # n2는 OpenBao가 끈다, o1은 OpenBao에만 있다


@pytest.mark.spec("HAG-005")
def test_local_mode_decides_by_the_inventory_and_never_reads_openbao(tmp_path, fake_openbao):
    clone_host(fake_openbao, "host-n1")
    docs = {"host-n1": _local_docs()}
    inv = entry_inventory(tmp_path, ["host-n1", "host-n2"], excluded=["host-n2"], source="local", local_docs=docs)
    res, out = run_entry(tmp_path, fake_openbao, inv, target="servers")
    assert res.returncode == 0, res.stdout + res.stderr
    assert set(out) == {"host-n1"} and fake_openbao.requests == []


# --- 접속 해석 -------------------------------------------------------------------------------------------------------


@pytest.mark.spec("BAO-013")
def test_a_password_login_hop_is_refused_before_any_connection(tmp_path, servers):
    """경유지가 비밀번호 로그인이면 접속 전에(프로브·입력 해석 전에) 거부한다."""
    eps = copy.deepcopy(servers.get("inventory", "assets/host-a/endpoints")[0])
    eps["ssh"]["via"] = "host-hop/ssh"
    servers.set("inventory", "assets/host-n1/endpoints", eps)
    servers.set("inventory", "assets/host-hop", {"description": "Fake hop", "type": "server"})
    servers.set(
        "inventory",
        "assets/host-hop/endpoints",
        {"ssh": {"protocol": "ssh", "address": "192.0.2.50", "port": 22, "credential": "root"}},
    )
    servers.set(
        "secrets", "assets/host-hop/credentials/root", {"type": "password", "username": "root", "password": "x-pw"}
    )
    inv = entry_inventory(tmp_path, ["host-n1"])
    res, out = run_entry(tmp_path, servers, inv, target="host-n1")
    text = res.stdout + res.stderr
    assert res.returncode != 0 and "VIA-HOP-LOGIN" in text and out == {}
    assert not (tmp_path / "ssh.log").exists()  # 프로브(ssh)까지 가지 않았다
    assert not [r for r in servers.reads() if r.doc and r.doc.endswith("host-n1/agents")]


@pytest.mark.spec("BAO-013")
def test_a_key_login_hop_becomes_a_proxy_command(tmp_path, servers):
    eps = copy.deepcopy(servers.get("inventory", "assets/host-a/endpoints")[0])
    eps["ssh"]["via"] = "host-hop/ssh"
    servers.set("inventory", "assets/host-n1/endpoints", eps)
    servers.set("inventory", "assets/host-hop", {"description": "Fake hop", "type": "server"})
    servers.set(
        "inventory",
        "assets/host-hop/endpoints",
        {
            "ssh": {
                "protocol": "ssh",
                "address": "192.0.2.50",
                "port": 22,
                "credential": "admin01",
                "identity": "automation",
            }
        },
    )
    servers.set(
        "secrets", "assets/host-hop/credentials/admin01", servers.get("secrets", "assets/host-a/credentials/admin01")[0]
    )
    inv = entry_inventory(tmp_path, ["host-n1"])
    res, out = run_entry(tmp_path, servers, inv, target="host-n1")
    assert res.returncode == 0, res.stdout + res.stderr
    probe = (tmp_path / "ssh.log").read_text()
    assert "ProxyCommand=" in probe and "192.0.2.50" in probe and "192.0.2.11" in probe


# --- 입력 해석: 출처와 관계없이 같은 규칙 ------------------------------------------------------------------------------


def _local_docs(secrets=SECRETS, agents=None):
    asset = {"description": "Fake host"}
    if agents:
        asset["agents"] = agents
    return {
        "inventory/assets/+": asset,
        "secrets/assets/+/agents": secrets,
        "inventory/services/openobserve": SERVICES["inventory/services/openobserve"],
        "inventory/services/rustfs": SERVICES["inventory/services/rustfs"],
    }


def _scenario(tmp_path, fake, source, secrets=SECRETS, agents=None):
    clone_host(fake, "host-n1", secrets=secrets, agents=agents)
    docs = {"host-n1": _local_docs(secrets, agents)}
    return entry_inventory(tmp_path, ["host-n1"], source=source, local_docs=docs)


@pytest.mark.spec("MON-030")
@pytest.mark.spec("MON-035")
@pytest.mark.parametrize("source", ["openbao", "local"])
@pytest.mark.parametrize("check", [False, True], ids=["normal", "check"])
def test_the_input_object_is_the_same_whichever_source_it_comes_from(tmp_path, fake_openbao, source, check):
    inv = _scenario(tmp_path, fake_openbao, source, agents={"otel": {"docker_metrics": True}})
    res, out = run_entry(tmp_path, fake_openbao, inv, target="host-n1", check=check)
    assert res.returncode == 0, res.stdout + res.stderr
    got = out["host-n1"]
    assert got["inputs"]["errors"] == [] and got["inputs"]["otel_docker_metrics"] is True
    assert got["secrets"] == SECRETS and got["services"]["rustfs"]["url"] == "https://s3.example.test"
    for secret in SECRETS.values():
        assert secret not in res.stdout + res.stderr
    openbao_reads = [r for r in fake_openbao.reads() if r.doc and r.doc.endswith("host-n1/agents")]
    assert bool(openbao_reads) is (source == "openbao")  # 블록이 없으면 OpenBao를 읽지 않는다


@pytest.mark.spec("MON-031")
@pytest.mark.parametrize("source", ["openbao", "local"])
@pytest.mark.parametrize("check", [False, True], ids=["normal", "check"])
def test_a_missing_required_key_fails_the_host_before_any_change_with_the_same_message(
    tmp_path, fake_openbao, source, check
):
    inv = _scenario(
        tmp_path, fake_openbao, source, secrets={k: v for k, v in SECRETS.items() if k != "restic_password"}
    )
    res, out = run_entry(tmp_path, fake_openbao, inv, target="host-n1", check=check)
    text = res.stdout + res.stderr
    assert res.returncode != 0 and out == {}  # 입력 해석 뒤의 태스크는 돌지 않았다
    assert (
        "host-n1: 입력 문서 조회 실패 또는 필수 키 누락" in text and "secrets/assets/+/agents.restic_password" in text
    )


@pytest.mark.spec("MON-034")
@pytest.mark.parametrize("source", ["openbao", "local"])
def test_a_non_excludable_exclude_fails_the_host_with_the_same_message(tmp_path, fake_openbao, source):
    inv = _scenario(tmp_path, fake_openbao, source, agents={"backup": {"exclude_paths": ["/etc"]}})
    res, out = run_entry(tmp_path, fake_openbao, inv, target="host-n1")
    text = res.stdout + res.stderr
    assert res.returncode != 0 and out == {}
    assert "host-n1: Host Agents 입력 검증 실패" in text and "agents.backup.exclude_paths" in text


@pytest.mark.spec("MON-032")
def test_a_missing_shared_service_document_fails_the_host(tmp_path, fake_openbao):
    inv = _scenario(tmp_path, fake_openbao, "openbao")
    fake_openbao.remove("inventory", "services/rustfs")
    res, out = run_entry(tmp_path, fake_openbao, inv, target="host-n1")
    assert res.returncode != 0 and out == {}
    assert "inventory/services/rustfs(문서 없음)" in res.stdout + res.stderr


@pytest.mark.spec("MON-033")
def test_the_collection_token_is_not_required_while_the_collector_stage_is_off(tmp_path, fake_openbao):
    """수집 단계 스위치(enable_otelcol)가 꺼지면(진입점 시험의 기본) 수집 토큰을 요구하지 않는다."""
    no_token = {k: v for k, v in SECRETS.items() if k != "ingest_token"}
    clone_host(fake_openbao, "host-n1", secrets=no_token)
    inv = entry_inventory(tmp_path, ["host-n1"])
    res, out = run_entry(tmp_path, fake_openbao, inv, target="host-n1")
    assert res.returncode == 0, res.stdout + res.stderr
    assert out["host-n1"]["secrets"] == no_token


@pytest.mark.spec("MON-030")
def test_an_unreachable_openbao_fails_the_host(tmp_path, fake_openbao):
    inv = _scenario(tmp_path, fake_openbao, "openbao")
    fake_openbao.deny("secrets", "assets/host-n1/agents")
    res, out = run_entry(tmp_path, fake_openbao, inv, target="host-n1")
    text = res.stdout + res.stderr
    assert res.returncode != 0 and out == {}
    assert "403" in text and "secrets/assets/host-n1/agents" in text


# --- 임시 개인키 ----------------------------------------------------------------------------------------------------


@pytest.mark.spec("BAO-020")
def test_temporary_private_keys_are_removed_after_a_successful_run(tmp_path, servers):
    inv = entry_inventory(tmp_path, ["host-n1", "host-n3"])
    res, out = run_entry(tmp_path, servers, inv, target="servers")
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "ssh.log").exists()  # 키 로그인 프로브까지 갔다(임시 키가 만들어졌다)
    assert leftover_keys(tmp_path) == []


@pytest.mark.spec("BAO-020")
def test_temporary_private_keys_are_removed_when_every_host_fails_after_they_were_written(tmp_path, servers):
    """뒤 플레이에서 모든 호스트가 실패하면 정리 플레이가 돌지 않는다: callback이 지운다. callback을 끄면 남는다(대조)."""
    for h in ("host-n1", "host-n3"):
        clone_host(servers, h, secrets={k: v for k, v in SECRETS.items() if k != "restic_password"})
    inv = entry_inventory(tmp_path, ["host-n1", "host-n3"])
    res, out = run_entry(tmp_path, servers, inv, target="servers", disable_cleanup_callback=True)
    assert res.returncode != 0 and out == {}
    assert leftover_keys(tmp_path) != [], (
        "대조 실패: 정리 플레이가 안 돌았는데도 키가 없다면 이 시험은 아무것도 보지 못한다"
    )
    for f in leftover_keys(tmp_path):
        os.remove(f)
    res, out = run_entry(tmp_path, servers, inv, target="servers")
    assert res.returncode != 0 and out == {}
    assert leftover_keys(tmp_path) == []


@pytest.mark.spec("HAG-004")
def test_connection_and_input_resolution_run_first_even_when_only_a_tag_is_asked_for(tmp_path, fake_openbao):
    inv = _scenario(tmp_path, fake_openbao, "openbao")
    res, out = run_entry(tmp_path, fake_openbao, inv, target="host-n1", tags="backup")
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "ssh.log").exists()  # 접속 해석(프로브)이 돌았다
    assert out["host-n1"]["inputs"]["errors"] == [] and out["host-n1"]["secrets"] == SECRETS
    assert leftover_keys(tmp_path) == []
