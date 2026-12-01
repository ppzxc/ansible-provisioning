"""Raw 경로 선택: /etc/redhat-release 자동 판별(MON-022)과 인벤토리 `raw_provisioning_path` 지정(ADR-0005 §2.5).

지정이 있으면 자동 판별보다 우선한다. 시험은 순수 함수와 probe.yml 배선만 본다(원격 호스트 없음).
"""

from pathlib import Path

import pytest
import yaml
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_probe import apply_raw_override

ROLE = Path(__file__).resolve().parent.parent / "collections/ansible_collections/ppzxc/provisioning/roles/monitoring"


@pytest.mark.spec("MON-022")
@pytest.mark.parametrize(
    "detected, major, flag, expected",
    [
        ("legacy_el6", "6", None, "legacy_el6"),
        ("legacy_el7", "7", "", "legacy_el7"),
        ("modern", "9", None, "modern"),
        ("legacy_el7", "7", "None", "legacy_el7"),
        ("legacy_el7", "7", False, "modern"),
        ("legacy_el6", "6", "false", "modern"),
        ("legacy_el7", "7", True, "legacy_el7"),
        ("legacy_el6", "6", "true", "legacy_el6"),
        ("modern", "8", False, "modern"),
    ],
)
def test_an_explicit_inventory_flag_wins_over_the_release_detection(detected, major, flag, expected):
    assert apply_raw_override(detected, major, flag) == expected


@pytest.mark.spec("MON-022")
def test_forcing_the_raw_path_on_a_release_that_is_not_centos_6_or_7_fails_instead_of_guessing():
    with pytest.raises(ValueError, match="raw_provisioning_path"):
        apply_raw_override("modern", "9", True)


@pytest.mark.spec("MON-022")
def test_the_probe_task_routes_the_detected_path_through_the_override_filter():
    tasks = yaml.safe_load((ROLE / "tasks" / "probe.yml").read_text(encoding="utf-8"))
    task = next(t for t in tasks if t.get("name", "").startswith("[MON-022]"))
    expr = task["ansible.builtin.set_fact"]["host_agents_os_path"]
    assert "host_agents_apply_raw_override" in expr and "raw_provisioning_path" in expr
