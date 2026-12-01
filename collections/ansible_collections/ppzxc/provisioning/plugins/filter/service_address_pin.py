"""Service Address Pin 필터 — 규칙은 module_utils/service_address_pin.py에 있다(얇은 어댑터)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ansible_collections.ppzxc.provisioning.plugins.module_utils.service_address_pin import (
    hosts_content,
    pin_errors,
    probe_targets,
)


class FilterModule:
    def filters(self) -> dict[str, Callable[..., Any]]:
        return {
            "service_address_pin_errors": pin_errors,
            "service_address_pin_probe_targets": probe_targets,
            "service_address_pin_hosts_content": hosts_content,
        }
