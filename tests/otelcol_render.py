"""otelcol 설정 렌더링 지점: monitoring 롤의 기본값·고정값 위에 가명 입력을 얹어 템플릿을 ansible로 렌더링한다.

원본: infra-automation tests/test_host_agents.py의 `_render_config`. 옵션 시험(컨테이너 로그·앱 텔레메트리·docker 지표·소음 규칙)이 공유한다.
"""

import subprocess
from pathlib import Path

import yaml
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_probe import resource_attributes

ROOT_DIR = Path(__file__).resolve().parent.parent
ROLE = ROOT_DIR / "collections" / "ansible_collections" / "ppzxc" / "provisioning" / "roles" / "monitoring"
MACHINE_ID = "0123456789abcdef0123456789abcdef"
OS_FACTS = {
    "machine_id": MACHINE_ID,
    "arch": "amd64",
    "type": "linux",
    "os_id": "rocky",
    "version": "9.3",
    "description": "Rocky Linux 9.3",
}
LOGS = [
    {"path": "/var/log/secure", "stream": "security_logs", "service": "auth"},
    {"path": "/var/log/audit/audit.log", "stream": "security_logs", "service": "audit"},
    {"path": "/var/log/messages", "stream": "system_logs", "service": "syslog"},
    {"path": "/var/log/app/*.log", "stream": "app_logs", "service": "app"},
]


def _render_config(tmp_path, _inventory=None, **over):
    vars_ = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text(encoding="utf-8"))
    vars_.update(yaml.safe_load((ROLE / "vars" / "main.yml").read_text(encoding="utf-8")))
    vars_.update(
        {
            "inventory_hostname": "h1",
            "host_agents_os_type": "linux",
            "host_agents_os_description": "Rocky Linux 9",
            "host_agents_journald": False,
            "o2_endpoint": "https://o2.example.com:5080",
            "o2_org": "default",
            "host_agents_secrets": {"ingest_token": "s3cr3t-token"},
            "host_agents_resource_attrs": resource_attributes("h1", "production", OS_FACTS, "192.0.2.10"),
            "host_agents_inputs": {"otel_docker_metrics": False, "otel_logs": LOGS},
        }
    )
    vars_.update(over)
    (tmp_path / "vars.yml").write_text(yaml.safe_dump(vars_))
    pb = tmp_path / "render.yml"
    inv = "localhost,"
    if _inventory:
        (tmp_path / "inv.yml").write_text(yaml.safe_dump(_inventory))
        inv = str(tmp_path / "inv.yml")
    tasks = [
        {"ansible.builtin.template": {"src": str(ROLE / "templates" / src), "dest": str(tmp_path / dest)}}
        for src, dest in (("otelcol-contrib.yaml.j2", "config.yaml"), ("secrets.env.j2", "secrets.env"))
    ]
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "become": False,
        "vars_files": [str(tmp_path / "vars.yml")],
        "tasks": tasks,
    }
    pb.write_text(yaml.safe_dump([play]))
    res = subprocess.run(
        ["ansible-playbook", "-i", inv, str(pb)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ROOT_DIR,
        timeout=120,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    return yaml.safe_load((tmp_path / "config.yaml").read_text()), (tmp_path / "config.yaml").read_text()
