"""Raw Provisioning Path filters: thin adapter over module_utils/raw_provisioning.py (call as ppzxc.provisioning.<name>)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ansible_collections.ppzxc.provisioning.plugins.module_utils import raw_provisioning as _raw

_NAMES = (
    "raw_parse_os_release",
    "raw_classify_os_path",
    "raw_read_cmd",
    "raw_read_extract",
    "raw_probe_cmd",
    "raw_push_changed",
    "raw_upload_changed",
    "raw_scp_argv",
    "raw_upload_finalize_cmd",
    "raw_check_diff",
    "raw_secret_notice",
    "raw_push_cmd",
    "raw_set_directives",
    "raw_changed",
    "raw_group_cmd",
    "raw_user_cmd",
    "raw_authorized_key_cmd",
    "raw_sysctl_directives",
    "raw_limits_directives",
    "raw_dir_cmd",
    "raw_switch_binary_cmd",
    "raw_exists_cmd",
    "raw_exists_results",
    "raw_exists_found",
    "raw_ssh_key_exists_cmd",
    "raw_rm_cmd",
    "raw_yum_cmd",
    "raw_sysctl_live_cmd",
    "raw_sudoers_line",
    "raw_service_cmd",
    "raw_sysv_service_cmd",
    "raw_timezone_cmd",
    "raw_selinux_cmd",
    "raw_iptables_cmd",
    "raw_iptables_absent",
    "raw_iptables_failed",
    "raw_firewalld_cmd",
    "raw_firewalld_present",
    "raw_firewalld_absent",
    "raw_firewalld_failed",
    "raw_firewalld_masquerade_off_cmd",
    "raw_default_iface_cmd",
    "raw_default_route_cmd",
    "raw_parse_default_route",
    "raw_firewalld_plan",
)


class FilterModule:
    def filters(self) -> dict[str, Callable[..., Any]]:
        return {name: getattr(_raw, name) for name in _NAMES}
