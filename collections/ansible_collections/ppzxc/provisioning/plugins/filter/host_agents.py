"""Host Agents 입력 필터 — 규칙은 module_utils/host_agents_inputs.py에 있다(얇은 어댑터)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_inputs import (
    openbao_gaps,
    resolve_inputs,
    secrets_of,
    shared_errors,
    valid_bucket,
)


class FilterModule:
    def filters(self) -> dict[str, Callable[..., Any]]:
        return {
            "host_agents_resolve_inputs": resolve_inputs,
            "host_agents_secrets": secrets_of,
            "host_agents_shared_errors": shared_errors,
            "host_agents_openbao_gaps": openbao_gaps,
            "host_agents_valid_bucket": valid_bucket,
        }
