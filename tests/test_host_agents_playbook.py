"""Host Agents 진입점(playbooks/host_agents.yml): 대상 규칙, 접속 해석·입력 해석이 먼저, 임시 키 정리.

실제 playbook을 `ansible-playbook`으로 돌린다. OpenBao는 공용 가짜 서버이고 `ssh`는 PATH 앞에 둔 스텁이다. 인벤토리는
가명(host-*, RFC 5737)이다. 단언은 외부에서 보이는 결과(어느 호스트가 돌았나, 어떤 문서를 읽었나, 실패 메시지, 남은 파일)만 본다.
"""

import copy
import glob
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml
from test_connection_resolution import _stub

ROOT_DIR = Path(__file__).resolve().parent.parent
ENTRY = ROOT_DIR / "playbooks" / "host_agents.yml"
KEY_GLOB = "*_bao_*_key*"

SECRETS = {
    "ingest_token": "fake-token-0003",
    "rustfs_access_key": "fake-access-0004",
    "rustfs_secret_key": "fake-secret-0005",
    "restic_password": "fake-restic-0006",
}
SERVICES = {
    "inventory/services/openobserve": {"url": "https://o2.example.test", "org": "fake-org"},
    "inventory/services/rustfs": {"url": "https://s3.example.test", "region": "fake-region-1"},
}
DUMP = (
    "{{ {'inputs': host_agents_inputs, 'secrets': host_agents_secrets, 'services': host_agents_services} | to_json }}"
)


def _clone_host(fake, name, secrets=SECRETS, agents=None):
    """host-a(키 로그인 identity, sudo)와 같은 접속 문서·에이전트 비밀을 `name`으로 올린다."""
    asset = copy.deepcopy(fake.get("inventory", "assets/host-a")[0])
    asset.pop("agents", None)
    if agents:
        asset["agents"] = agents
    fake.set("inventory", f"assets/{name}", asset)
    fake.set("inventory", f"assets/{name}/endpoints", fake.get("inventory", "assets/host-a/endpoints")[0])
    for cred in ("admin01", "root"):
        fake.set(
            "secrets", f"assets/{name}/credentials/{cred}", fake.get("secrets", f"assets/host-a/credentials/{cred}")[0]
        )
    if secrets is not None:
        fake.set("secrets", f"assets/{name}/agents", secrets)


def _inventory(tmp_path, hosts, excluded=(), others=(), source="openbao", local_docs=None):
    """servers 그룹(hosts), host_agents_excluded 그룹, servers 밖 호스트(others)."""
    # 로컬 연결의 시험 호스트는 이 머신이다: sudo 없이 돌고(become 끔), 변경 단계는 tags=always로 건너뛴다(run_entry).
    base = {"ansible_connection": "local", "ansible_become": False}
    flag = {"host_agents_openbao": {}} if source == "openbao" else {}

    def host_vars(h):
        extra = {"host_agents_local_docs": (local_docs or {}).get(h, {})} if source == "local" else {}
        return {**base, **flag, **extra}

    inv = {
        "all": {
            "children": {
                "servers": {"hosts": {h: host_vars(h) for h in hosts}},
                "host_agents_excluded": {"hosts": {h: {} for h in excluded}},
                "loadbalancers": {"hosts": {h: host_vars(h) for h in others}},
            }
        }
    }
    path = tmp_path / "inv.yml"
    path.write_text(yaml.safe_dump(inv))
    return path


def run_entry(
    tmp_path,
    fake,
    inventory,
    target=None,
    extra_vars=None,
    check=False,
    disable_cleanup_callback=False,
    tags=None,
    ssh_rc=0,
):
    """host_agents.yml 다음에 입력 객체를 덤프하는 플레이를 붙여 돌린다. (결과, 호스트별 덤프)."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    _stub(bindir / "ssh", f'printf "%s\\n" "$*" >> "$STUB_SSH_LOG"\nexit {ssh_rc}\n')
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir(exist_ok=True)
    wrapper = tmp_path / "wrapper.yml"
    wrapper.write_text(
        yaml.safe_dump(
            [
                {"ansible.builtin.import_playbook": str(ENTRY)},
                {
                    "hosts": "{{ target_hosts | regex_replace('\\s*,\\s*', ':') }}:&servers:!host_agents_excluded",
                    "gather_facts": False,
                    "connection": "local",
                    "tasks": [
                        {
                            "name": "Dump",
                            "when": "host_agents_inputs is defined",
                            "tags": ["always"],
                            "ansible.builtin.copy": {
                                "content": DUMP,
                                "dest": f"{tmp_path}/out-{{{{ inventory_hostname }}}}.json",
                                "mode": "0600",
                            },
                            "check_mode": False,
                        }
                    ],
                },
            ]
        )
    )
    env = dict(
        os.environ,
        PATH=f"{bindir}:{os.environ['PATH']}",
        STUB_SSH_LOG=str(tmp_path / "ssh.log"),
        VAULT_ADDR=fake.url,
        VAULT_ROLE_ID="fake-role",
        VAULT_SECRET_ID="fake-secret",
        ANSIBLE_NOCOLOR="1",
        TMPDIR=str(tmpdir),
    )
    if disable_cleanup_callback:
        env["ANSIBLE_CALLBACKS_ENABLED"] = "ansible.builtin.timer"  # 정리 callback만 끈다
    cmd = ["ansible-playbook", "-i", str(inventory), str(wrapper)]
    if target is not None:
        cmd += ["-e", json.dumps({"target_hosts": target})]  # JSON이라 공백이 든 값도 한 값이다
    if check:
        cmd.append("--check")
    # 입력 해석·프로브(always)만 돌린다: 설치·설정 단계가 이 머신에 otelcol을 깔지 않게 한다(그 단계는 molecule과 정적 시험이 본다).
    cmd += ["--tags", tags or "always"]
    for k, v in (extra_vars or {}).items():
        cmd += ["-e", json.dumps({k: v})]
    res = subprocess.run(
        cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=ROOT_DIR, timeout=300, env=env
    )
    out = {p.stem[4:]: json.loads(p.read_text()) for p in tmp_path.glob("out-*.json")}
    return res, out


def recap_hosts(res):
    """PLAY RECAP에 오른 호스트(play 0이 도는 localhost 제외)."""
    recap = res.stdout.split("PLAY RECAP", 1)[1]
    return {m.group(1) for m in re.finditer(r"^(\S+)\s*:\s+ok=", recap, re.M)} - {"localhost"}


def leftover_keys(tmp_path):
    return glob.glob(str(tmp_path / "tmp" / KEY_GLOB))


@pytest.fixture
def servers(fake_openbao):
    for h in ("host-n1", "host-n2", "host-n3", "host-lb1", "host-n4"):
        _clone_host(fake_openbao, h)
    return fake_openbao


# --- 대상 규칙 -------------------------------------------------------------------------------------------------------


@pytest.mark.spec("HAG-001")
@pytest.mark.parametrize(
    "target", ["host-n1,host-n2,host-n3,host-lb1", "host-n1, host-n2 , host-n3,host-lb1", "servers"]
)
def test_targets_are_target_hosts_within_servers_minus_the_excluded_even_for_comma_lists(tmp_path, servers, target):
    inv = _inventory(tmp_path, ["host-n1", "host-n2", "host-n3"], excluded=["host-n2"], others=["host-lb1"])
    res, out = run_entry(tmp_path, servers, inv, target=target)
    assert res.returncode == 0, res.stdout + res.stderr
    assert recap_hosts(res) == {"host-n1", "host-n3"}
    assert set(out) == {"host-n1", "host-n3"}
    # 제외·servers 밖 호스트의 문서는 접속 해석 단계에서도 읽지 않는다.
    read_docs = {r.doc for r in servers.reads()}
    assert not {d for d in read_docs if "host-n2" in d or "host-lb1" in d}, read_docs


@pytest.mark.spec("HAG-002")
def test_target_hosts_is_required_and_nothing_is_read_or_changed_without_it(tmp_path, servers):
    inv = _inventory(tmp_path, ["host-n1", "host-n2"])
    res, out = run_entry(tmp_path, servers, inv, target=None)
    assert res.returncode != 0 and "target_hosts" in res.stdout + res.stderr
    assert servers.requests == [] and out == {}


@pytest.mark.spec("HAG-003")
def test_hosts_run_one_quarter_at_a_time_so_a_failing_first_batch_stops_the_rest(tmp_path, servers):
    """4대를 25%씩(1대) 돈다: 첫 호스트의 입력 검증이 실패하면 나머지 배치는 시작도 하지 않는다."""
    _clone_host(servers, "host-n1", secrets={k: v for k, v in SECRETS.items() if k != "restic_password"})
    inv = _inventory(tmp_path, ["host-n1", "host-n2", "host-n3", "host-n4"])
    res, out = run_entry(tmp_path, servers, inv, target="servers")
    assert res.returncode != 0 and out == {}
    agents_reads = [r.doc for r in servers.reads() if r.doc and r.doc.endswith("/agents")]
    assert agents_reads == ["assets/host-n1/agents"], agents_reads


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
    inv = _inventory(tmp_path, ["host-n1"])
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
    inv = _inventory(tmp_path, ["host-n1"])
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
    _clone_host(fake, "host-n1", secrets=secrets, agents=agents)
    docs = {"host-n1": _local_docs(secrets, agents)}
    return _inventory(tmp_path, ["host-n1"], source=source, local_docs=docs)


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
def test_a_backup_only_host_does_not_need_the_collection_token(tmp_path, fake_openbao):
    no_token = {k: v for k, v in SECRETS.items() if k != "ingest_token"}
    _clone_host(fake_openbao, "host-n1", secrets=no_token)
    inv = _inventory(tmp_path, ["host-n1"])
    inv_data = yaml.safe_load(inv.read_text())
    inv_data["all"]["children"]["host_agents_backup_only"] = {"hosts": {"host-n1": {}}}
    inv.write_text(yaml.safe_dump(inv_data))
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
    inv = _inventory(tmp_path, ["host-n1", "host-n3"])
    res, out = run_entry(tmp_path, servers, inv, target="servers")
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "ssh.log").exists()  # 키 로그인 프로브까지 갔다(임시 키가 만들어졌다)
    assert leftover_keys(tmp_path) == []


@pytest.mark.spec("BAO-020")
def test_temporary_private_keys_are_removed_when_every_host_fails_after_they_were_written(tmp_path, servers):
    """뒤 플레이에서 모든 호스트가 실패하면 정리 플레이가 돌지 않는다: callback이 지운다. callback을 끄면 남는다(대조)."""
    for h in ("host-n1", "host-n3"):
        _clone_host(servers, h, secrets={k: v for k, v in SECRETS.items() if k != "restic_password"})
    inv = _inventory(tmp_path, ["host-n1", "host-n3"])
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
    res, out = run_entry(
        tmp_path, fake_openbao, inv, target="host-n1", tags="backup", extra_vars={"enable_backup": False}
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "ssh.log").exists()  # 접속 해석(프로브)이 돌았다
    assert out["host-n1"]["inputs"]["errors"] == [] and out["host-n1"]["secrets"] == SECRETS
    assert leftover_keys(tmp_path) == []
