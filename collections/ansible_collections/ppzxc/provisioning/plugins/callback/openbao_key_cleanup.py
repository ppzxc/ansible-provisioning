"""실행 전체의 always: 접속 준비가 만든 임시 개인키 파일을 실행이 어떻게 끝나든 지운다.

접속 해석(``playbooks/common/resolve_connection.yml``)은 호스트마다 ``ansible.builtin.tempfile``로 ``*_bao_admin_key``·
``*_bao_boot_key``·``*_bao_hop_key`` 파일을 만들고 그 안에 개인키를 둔다(passphrase를 벗길 때는 옆에 ``.askpass`` 헬퍼도
둔다). 정상 경로에서는 정리 플레이(``cleanup_connection.yml``)가, 접속 해석 실패는 그 호스트의 rescue가 지운다. 그러나
뒤 플레이에서 모든 호스트가 실패하면 ansible-playbook은 남은 플레이(정리 플레이 포함)를 돌지 않는다.
이 callback은 만들어진 파일을 기억해 두었다가 플레이북 끝(``v2_playbook_on_stats``, 중단돼도 불린다)과 프로세스 종료
(atexit, Ctrl-C 포함)에 지운다. 그래도 남은 것(SIGKILL 등)은 다음 실행 첫머리가 12시간 기준으로 지운다.
ansible.cfg의 ``callbacks_enabled``로 켠다.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import re
from typing import Any

from ansible.plugins.callback import CallbackBase

DOCUMENTATION = r"""
name: openbao_key_cleanup
author: ppzxc
type: aggregate
short_description: OpenBao 접속 임시 개인키 파일을 실행 끝(실패·중단 포함)에 지운다
description:
  - tempfile 태스크가 만든 C(*_bao_admin_key)·C(*_bao_boot_key)·C(*_bao_hop_key) 파일과 C(.askpass) 헬퍼를 기억했다가
    플레이북 끝과 프로세스 종료 때 지운다.
requirements:
  - ansible.cfg callbacks_enabled에 ppzxc.provisioning.openbao_key_cleanup
"""

KEY_FILE = re.compile(r"_bao_(admin|boot|hop)_key$")
TEMPFILE_ACTIONS = ("ansible.builtin.tempfile", "tempfile", "ansible.legacy.tempfile")


def is_key_file(path: Any) -> bool:
    return isinstance(path, str) and os.path.isabs(path) and KEY_FILE.search(path) is not None


class CallbackModule(CallbackBase):  # type: ignore[misc]
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "aggregate"
    CALLBACK_NAME = "ppzxc.provisioning.openbao_key_cleanup"
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.key_files: set[str] = set()
        atexit.register(self.remove_key_files)

    def v2_runner_on_ok(self, result: Any) -> None:
        if result._task.action not in TEMPFILE_ACTIONS:
            return
        path = result._result.get("path")
        if is_key_file(path):
            self.key_files.add(path)

    def v2_playbook_on_stats(self, stats: Any) -> None:
        self.remove_key_files()

    def remove_key_files(self) -> None:
        for path in sorted(self.key_files):
            for target in (path, path + ".askpass"):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(target)
        self.key_files.clear()
