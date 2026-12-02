"""host_agents.yml 진입점 시험의 공용 하네스: 가짜 OpenBao 호스트 복제, 인벤토리, 입력 덤프 플레이로 감싼 실행.

역할을 추가하면 ROLE_SWITCHES에 그 `enable_*` 변수를 한 줄 더하면 모든 진입점 시험이 그 역할을 기본으로 끈다.
"""

import copy
import json
import os
import subprocess

import yaml
from _helpers import ROOT_DIR, stub_bin

ENTRY = ROOT_DIR / "playbooks" / "host_agents.yml"

# 진입점을 돌리는 시험은 설치·설정 단계가 이 머신에 아무것도 깔지 않게 역할 스위치를 끈다(그 단계는 molecule과 정적 시험이 본다).
ROLE_SWITCHES = ("enable_otelcol", "enable_backup", "enable_raid_status", "enable_time_sync")


def entry_extra_args(keep_enabled=()):
    """`ansible-playbook`에 붙일 `-e` 인자: become 끔, `keep_enabled`에 없는 역할 스위치는 모두 끔."""
    values = {"ansible_become": False, **{k: False for k in ROLE_SWITCHES if k not in keep_enabled}}
    return [arg for k, v in values.items() for arg in ("-e", json.dumps({k: v}))]


SECRETS = {
    "ingest_token": "fake-token-0003",
    "rustfs_access_key": "fake-access-0004",
    "rustfs_secret_key": "fake-secret-0005",
    "restic_password": "fake-restic-0006",
}
DUMP = (
    "{{ {'inputs': host_agents_inputs, 'secrets': host_agents_secrets, 'services': host_agents_services,"
    " 'tcpcheck_roster': otel_tcpcheck_roster,"
    " 'o2_health_checker': host_agents_o2_health_checker | default(None)} | to_json }}"
)


def clone_host(fake, name, secrets=SECRETS, agents=None, host_agents=None):
    """host-a(키 로그인 identity, sudo)와 같은 접속 문서·에이전트 비밀을 `name`으로 올린다. `host_agents`는 Asset 문서의 적용 여부 절."""
    asset = copy.deepcopy(fake.get("inventory", "assets/host-a")[0])
    asset.pop("agents", None)
    if agents:
        asset["agents"] = agents
    if host_agents is not None:
        asset["host_agents"] = host_agents
    fake.set("inventory", f"assets/{name}", asset)
    fake.set("inventory", f"assets/{name}/endpoints", fake.get("inventory", "assets/host-a/endpoints")[0])
    for cred in ("admin01", "root"):
        fake.set(
            "secrets", f"assets/{name}/credentials/{cred}", fake.get("secrets", f"assets/host-a/credentials/{cred}")[0]
        )
    if secrets is not None:
        fake.set("secrets", f"assets/{name}/agents", secrets)


def entry_inventory(tmp_path, hosts, *, excluded=(), others=(), source="openbao", local_docs=None, checker=None):
    """servers 그룹(hosts), host_agents_excluded 그룹, servers 밖 호스트(others). ``checker``는 all 변수 host_agents_o2_health_checker.

    운영 인벤토리처럼 `host_agents_openbao`는 all 변수다(인벤토리에 없고 OpenBao에만 있는 호스트도 같은 모드로 돈다).
    로컬 연결의 시험 호스트는 이 머신이다: sudo 없이 돌고(become 끔), 변경 단계는 tags=always로 건너뛴다(run_entry).
    """
    all_vars = {"ansible_connection": "local", "ansible_become": False}
    if source == "openbao":
        all_vars["host_agents_openbao"] = {}
    if checker is not None:
        all_vars["host_agents_o2_health_checker"] = checker

    def host_vars(h):
        return {"host_agents_local_docs": (local_docs or {}).get(h, {})} if source == "local" else {}

    inv = {
        "all": {
            "vars": all_vars,
            "children": {
                "servers": {"hosts": {h: host_vars(h) for h in hosts}},
                "host_agents_excluded": {"hosts": {h: {} for h in excluded}},
                "loadbalancers": {"hosts": {h: host_vars(h) for h in others}},
            },
        }
    }
    path = tmp_path / "inv.yml"
    path.write_text(yaml.safe_dump(inv))
    return path


def run_entry(
    tmp_path,
    fake,
    inventory,
    *,
    target=None,
    extra_vars=None,
    keep_enabled=(),
    check=False,
    disable_cleanup_callback=False,
    tags=None,
    ssh_rc=0,
):
    """host_agents.yml 다음에 입력 객체를 덤프하는 플레이를 붙여 돌린다. (결과, 호스트별 덤프)."""
    bindir = stub_bin(tmp_path, {"ssh": f'printf "%s\\n" "$*" >> "$STUB_SSH_LOG"\nexit {ssh_rc}'})
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir(exist_ok=True)
    wrapper = tmp_path / "wrapper.yml"
    wrapper.write_text(
        yaml.safe_dump(
            [
                {"ansible.builtin.import_playbook": str(ENTRY)},
                {
                    "hosts": "host_agents_targets",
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
    cmd += entry_extra_args(keep_enabled)
    for k, v in (extra_vars or {}).items():
        cmd += ["-e", json.dumps({k: v})]
    res = subprocess.run(
        cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=ROOT_DIR, timeout=300, env=env, check=False
    )
    out = {p.stem[4:]: json.loads(p.read_text()) for p in tmp_path.glob("out-*.json")}
    return res, out
