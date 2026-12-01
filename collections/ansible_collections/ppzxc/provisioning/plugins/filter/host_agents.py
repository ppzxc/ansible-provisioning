"""Host Agents 필터 — 규칙은 module_utils/host_agents_inputs.py·host_agents_probe.py에 있다(얇은 어댑터)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ansible.utils.display import Display
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_inputs import (
    openbao_gaps,
    resolve_inputs,
    secrets_of,
    shared_errors,
    valid_bucket,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_probe import (
    apply_raw_override,
    glob_regex,
    os_probe_cmd,
    parse_os_probe,
    resource_attributes,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_tcpcheck import tcpcheck_targets


def warn(msg: Any) -> str:
    """msg를 진짜 Ansible `[WARNING]`(집계됨, stderr)으로 내고 그대로 돌려준다.

    내장 warn 액션이 없고 debug 줄은 긴 출력에서 놓치기 쉽다. 같은 경고문은 한 번만 찍히므로 호스트 이름을 메시지에 넣는다.
    """
    Display().warning(str(msg))
    return str(msg)


class FilterModule:
    def filters(self) -> dict[str, Callable[..., Any]]:
        return {
            "host_agents_resolve_inputs": resolve_inputs,
            "host_agents_secrets": secrets_of,
            "host_agents_shared_errors": shared_errors,
            "host_agents_openbao_gaps": openbao_gaps,
            "host_agents_valid_bucket": valid_bucket,
            "host_agents_os_probe_cmd": os_probe_cmd,
            "host_agents_apply_raw_override": apply_raw_override,
            "host_agents_parse_os_probe": parse_os_probe,
            "host_agents_glob_regex": glob_regex,
            "host_agents_resource_attributes": resource_attributes,
            "host_agents_warn": warn,
            "host_agents_tcpcheck_targets": tcpcheck_targets,
        }
