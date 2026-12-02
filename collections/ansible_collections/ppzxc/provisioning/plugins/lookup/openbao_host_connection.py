"""호스트 하나의 접속 해석 묶음 lookup — Asset 문서, 관리·부트스트랩 연결. resolve_connection.yml이 호스트당 한 번 부른다."""

from __future__ import annotations

from typing import Any

from ansible.plugins.lookup import LookupBase
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    ConnectionResolutionError,
    host_connections,
    preference_list,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_reader import Reader, display

DOCUMENTATION = r"""
name: openbao_host_connection
author: ppzxc
short_description: 호스트의 Asset 문서·관리 연결·부트스트랩 연결
description:
  - 결과 맵(C(asset), C(admin_credential), C(bootstrap_credential), C(admin), C(bootstrap), C(admin_names))은 비밀을
    담는다. 호출하는 태스크는 no_log여야 한다. Operator 공개키 문서는 읽지 않는다.
options:
  _terms:
    description: Asset 관리번호(인벤토리 호스트명).
    required: true
  preference:
    description: Endpoint 이름의 선호 순서 목록.
    type: list
    required: true
  requires_access:
    description: true면 Asset 문서에 access 절이 없을 때 [ACCESS-MISSING]으로 실패한다(프로비저닝 대상).
    type: bool
    default: false
  legacy:
    description:
      - 인벤토리 호스트 변수 C(ssh_legacy_algorithms)의 값(bool).
      - 결과의 C(legacy_algorithms)는 C(legacy_env) > Endpoint C(legacy_algorithms) > C(legacy) > false로 정한 bool이다.
    default: null
  legacy_env:
    description: Extra variable C(ssh_legacy_algorithms_override)의 값(호스트 -> bool 맵).
    default: null
"""


class LookupModule(LookupBase):  # type: ignore[misc]
    def run(self, terms: list[Any], variables: dict[str, Any] | None = None, **kwargs: Any) -> list[Any]:
        reader = Reader(variables or {}, self._templar)
        preference = kwargs.get("preference")
        if not preference:
            raise ConnectionResolutionError("preference(Endpoint 선호 순서 목록)가 필요합니다")
        requires = bool(kwargs.get("requires_access", False))
        try:
            return [
                host_connections(
                    reader.read,
                    str(t),
                    preference_list(preference),
                    requires,
                    legacy=kwargs.get("legacy"),
                    legacy_env=kwargs.get("legacy_env"),
                )
                for t in terms
            ]
        except ConnectionResolutionError as exc:
            display.error(str(exc))
            raise
