"""OpenBao 접속 해석 필터 — 규칙은 module_utils/openbao_connection.py·openbao_required.py에 있다(얇은 어댑터)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    connection_summary,
    python_interpreter,
    ssh_common_args,
    ssh_options,
    ssh_proxy_command,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_required import openbao_required_gaps


class FilterModule:
    def filters(self) -> dict[str, Callable[..., Any]]:
        return {
            "openbao_ssh_proxy_command": ssh_proxy_command,
            "openbao_ssh_common_args": ssh_common_args,
            "openbao_ssh_options": ssh_options,
            "openbao_connection_summary": connection_summary,
            "openbao_python_interpreter": python_interpreter,
            "openbao_required_gaps": openbao_required_gaps,
        }
