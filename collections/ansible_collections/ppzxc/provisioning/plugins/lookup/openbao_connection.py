"""Asset 접속 해석 lookup — 결정은 module_utils/openbao_connection.py의 resolve(순수 함수)에 있다."""

from __future__ import annotations

from typing import Any

from ansible.plugins.lookup import LookupBase
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    ConnectionResolutionError,
    preference_list,
    resolve,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_reader import Reader, display

DOCUMENTATION = r"""
name: openbao_connection
author: ppzxc
short_description: Asset 접속 해석(Endpoint 선택, 로그인, 승격, via 체인)
description:
  - 결과 맵은 비밀을 담는다. 호출하는 태스크는 no_log여야 한다.
options:
  _terms:
    description: Asset 관리번호(인벤토리 호스트명).
    required: true
  preference:
    description: Endpoint 이름의 선호 순서 목록.
    type: list
    required: true
  credential:
    description: 기본 대신 쓸 Credential 이름(access 절의 admin·bootstrap).
    type: str
"""


class LookupModule(LookupBase):  # type: ignore[misc]
    def run(self, terms: list[Any], variables: dict[str, Any] | None = None, **kwargs: Any) -> list[Any]:
        reader = Reader(variables or {}, self._templar)
        preference = kwargs.get("preference")
        if not preference:
            raise ConnectionResolutionError("preference(Endpoint 선호 순서 목록)가 필요합니다")
        try:
            return [resolve(reader.read, str(t), preference_list(preference), kwargs.get("credential")) for t in terms]
        except ConnectionResolutionError as exc:
            display.error(str(exc))  # no_log 태스크에서도 실패 사유(문서 경로·키 이름, 비밀 없음)가 보인다
            raise
