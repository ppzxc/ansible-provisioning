"""공용 OpenBao 읽기 지점 lookup. 규칙과 구현은 module_utils/openbao_reader.py에 있다(이 파일은 얇은 어댑터)."""

from __future__ import annotations

from typing import Any

from ansible.plugins.lookup import LookupBase
from ansible_collections.ppzxc.provisioning.plugins.module_utils import openbao_reader as core

DOCUMENTATION = r"""
name: openbao_doc
author: ppzxc
short_description: 공용 OpenBao 읽기 지점(KV v2, 읽기 전용, 네임스페이스 infra)
description:
  - C(<마운트>/<문서 경로>) 문서를 읽어 데이터 맵을 돌려준다. 마운트는 C(inventory)·C(secrets)뿐이다.
  - C(@token)은 AppRole로 로그인한 토큰이다(플레이당 한 번 받아 변수 C(_vault_token)으로 넘긴다).
  - 결과는 비밀일 수 있어 호출하는 태스크는 no_log여야 한다. 실패 사유(문서 경로·상태 코드)는 표시 채널로 따로 낸다.
options:
  _terms:
    description: 문서 경로(C(inventory/assets/host-a)) 또는 C(@token).
    required: true
  required:
    description: false면 없는 문서(404)를 빈 맵으로 돌려준다.
    type: bool
    default: true
  quiet:
    description: errors='ignore'·'warn'으로 실패를 직접 다루는 호출은 true로 표시 수준을 ERROR에서 -vv로 낮춘다.
    type: bool
    default: false
"""


class LookupModule(LookupBase):  # type: ignore[misc]
    def run(self, terms: list[Any], variables: dict[str, Any] | None = None, **kwargs: Any) -> list[Any]:
        core.set_quiet(bool(kwargs.pop("quiet", False)))
        reader = core.Reader(variables or {}, self._templar)
        required = bool(kwargs.get("required", True))
        try:
            return [reader.token() if term == "@token" else reader.read(str(term), required) for term in terms]
        finally:
            core.set_quiet(False)
