"""legacy.yml(CentOS 6/7) 태스크를 로컬 연결로 돌리는 공용 하네스. el7·el6·backup_raw 시험이 함께 쓴다."""

import getpass
import json
import os
import subprocess

import yaml
from _helpers import AGENT, GROUP, MON, OWNER, ROOT_DIR, load_tasks, load_yaml, scp_stub, stub_bin
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_probe import (
    resource_attributes as host_agents_resource_attributes,
)


def gated_ids(path):
    """(SPEC-ID, effective OS gate) for every task in a legacy file; the gate is the task's own os_path condition."""
    out = []
    for t in load_tasks(path):
        if not t.get("name", "").startswith("[") or "block" in t:
            continue
        conds = t.get("when", [])
        conds = conds if isinstance(conds, list) else [conds]
        gate = next((c.split("== ")[1].strip("'") for c in conds if str(c).startswith("host_agents_os_path == ")), None)
        out.append((t["name"].split("]")[0].lstrip("["), gate))
    return out


def env_vars(tmp_path):
    """Role defaults + constants, redirected into tmp_path, as extra-vars (highest precedence)."""
    v = {}
    for f in (
        AGENT / "defaults" / "main.yml",
        MON / "defaults" / "main.yml",
        AGENT / "vars" / "main.yml",
        MON / "vars" / "main.yml",
    ):
        v.update(load_yaml(f))
    t = str(tmp_path)
    for d in ("etc/systemd", "etc/cron.d", "etc/logrotate.d", "sbin"):  # exist on a real host
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    v.update(
        {
            "host_agents_os_path": "legacy_el7",
            "host_agents_os_arch": "amd64",
            "host_agents_os_type": "linux",
            "host_agents_os_description": "CentOS Linux 7 (Core)",
            "host_agents_os_family": "RedHat",
            "host_agents_os_major_version": "7",
            "host_agents_owner": OWNER,
            "host_agents_group": GROUP,
            "host_agents_cache_dir": t + "/cache",
            "host_agents_install_root": t + "/opt",
            "host_agents_bin_dir": t + "/bin",
            "otelcol_storage_dir": t + "/var/otelcol",
            "otelcol_config_dir": t + "/etc/otelcol",
            "otelcol_config_path": t + "/etc/otelcol/config.yaml",
            "otelcol_secrets_dir": t + "/etc/otelcol-contrib",
            "otelcol_secrets_path": t + "/etc/otelcol-contrib/secrets.env",
            "otelcol_systemd_unit_dir": t + "/etc/systemd",
            "o2_endpoint": "https://o2.example:5080",
            "o2_org": "default",
            "host_agents_inputs": {
                "otel_logs": [
                    {"path": "/var/log/messages", "stream": "system_logs"},
                    {"path": "/var/log/secure", "stream": "security_logs"},
                ],
                "otel_docker_metrics": False,
            },
            "host_agents_secrets": {
                "ingest_token": "s3cr3t-token",
                "rustfs_access_key": "AKIA-secret",
                "rustfs_secret_key": "S3-secret",
            },
            "host_agents_journald": False,
            "host_agents_resource_attrs": host_agents_resource_attributes(
                "h1",
                "production",
                {
                    "arch": "amd64",
                    "type": "linux",
                    "os_id": "centos",
                    "version": "7.9.2009",
                    "description": "CentOS Linux 7 (Core)",
                    "machine_id": "",
                },
                "192.0.2.7",
            ),
        }
    )
    return v


def play(tmp_path, tasks, extra, *, check=False, tags=None, path_env=None, handlers=None):
    vars_file = tmp_path / "vars.json"
    vars_file.write_text(json.dumps(extra))
    pb = tmp_path / "pb.yml"
    pb.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "gather_facts": False,
                    "connection": "local",
                    "become": False,
                    "vars": {
                        "ansible_user": getpass.getuser(),
                        "ansible_host": "127.0.0.1",
                        "ansible_port": 2222,
                        "ansible_ssh_private_key_file": "/tmp/secret-key-path",
                        # main.yml 이 role_path 를 이 이름으로 넘긴다. 태스크 파일을 직접 돌리는 시험도 같은 값을 준다.
                        "_monitoring_role_path": str(MON),
                    },
                    "tasks": tasks,
                    "handlers": handlers or [],
                }
            ]
        )
    )
    env = dict(os.environ, ANSIBLE_NOCOLOR="1", **(path_env or {}))
    cmd = ["ansible-playbook", "-i", "localhost,", str(pb), "-e", "@" + str(vars_file)]
    if check:
        cmd += ["--check", "--diff"]
    if tags:
        cmd += ["--tags", tags]
    return subprocess.run(
        cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=ROOT_DIR, timeout=300, env=env, check=False
    )


def fakebin(tmp_path):
    """Fake scp (copy) and systemctl (stateful, logged) on PATH."""
    stub_bin(
        tmp_path,
        {
            "scp": scp_stub(tmp_path),
            "systemctl": (
                f'echo "$@" >> {tmp_path}/systemctl.log\nst={tmp_path}/systemctl.state; touch "$st"\n'
                'case "$1" in\n is-enabled) grep -q "^enabled $2$" "$st";;\n is-active) grep -q "^active $2$" "$st";;\n'
                ' enable) echo "enabled $2" >> "$st";;\n start) echo "active $2" >> "$st";;\n *) true;;\nesac'
            ),
        },
        "fakebin",
    )
    return {"PATH": f"{tmp_path / 'fakebin'}:{os.environ['PATH']}"}
