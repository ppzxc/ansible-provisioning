"""monitoring 롤의 docker 의존: docker 소켓 그룹 조회(MON-067)와 옛 docker.service.wants 링크 정리(MON-072/073).

원본: infra-automation tests/test_host_agents.py(docker 그룹 조회 구조 시험).
"""

from pathlib import Path

import pytest
import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
ROLE = ROOT_DIR / "collections" / "ansible_collections" / "ppzxc" / "provisioning" / "roles" / "monitoring"


def _flat(items):
    for t in items:
        yield t
        yield from _flat(t.get("block", []))


def _main():
    extra = yaml.safe_load((ROLE / "tasks" / "docker_wants.yml").read_text(encoding="utf-8"))
    return list(_flat(yaml.safe_load((ROLE / "tasks" / "main.yml").read_text(encoding="utf-8")) + extra))


def _task(prefix, tasks):
    return next(t for t in tasks if t.get("name", "").startswith(prefix))


@pytest.mark.spec("MON-067")
def test_docker_group_is_looked_up_only_when_docker_metrics_are_on_and_feeds_the_user_groups():
    tasks = _main()
    names = [t.get("name", "") for t in tasks]
    look = _task("[MON-067]", tasks)
    assert look["check_mode"] is False and look["failed_when"] is False
    assert look["ansible.builtin.getent"]["key"] == "{{ otel_docker_group }}"
    assert "host_agents_inputs.otel_docker_metrics | bool" in look["when"]
    assert next(i for i, n in enumerate(names) if "[MON-067]" in n) < next(
        i for i, n in enumerate(names) if "[MON-002]" in n
    )
    groups = _task("[MON-002]", tasks)["ansible.builtin.user"]["groups"]
    assert "otel_docker_group" in groups and "_otelcol_docker_group" in groups


@pytest.mark.spec("MON-072")
def test_legacy_docker_wants_link_is_removed_on_systemd():
    t = _task("[MON-072]", _main())
    f = t["ansible.builtin.file"]
    assert f["state"] == "absent" and f["dest"].endswith("/docker.service.wants/otelcol-contrib.service")
    assert 'ansible_service_mgr == "systemd"' in t["when"]


@pytest.mark.spec("MON-073")
def test_systemd_is_reloaded_only_when_the_wants_link_changed():
    t = _task("[MON-073]", _main())
    assert t["ansible.builtin.systemd"]["daemon_reload"] is True
    assert t["when"] == ["_otelcol_docker_wants is changed"]
