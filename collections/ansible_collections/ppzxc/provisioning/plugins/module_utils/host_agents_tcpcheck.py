"""서버 도달성(tcp_check) 대상 규칙(MON-229). 출처(OpenBao Endpoint 문서)와 무관한 순수 함수다."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from ansible.errors import AnsibleFilterError
from ansible.utils.display import Display


def _blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def tcpcheck_targets(
    roster: Sequence[str],
    endpoints_by_host: Mapping[str, Any] | None,
    endpoint: str = "ssh",
    skip_unregistered: bool = False,  # noqa: FBT001, FBT002 - Jinja 필터는 위치 인자도 받는다
) -> list[str]:
    """roster 순서대로 'address:port' 목록을 만든다. 실행 범위(target_hosts)와 무관하다.

    ``endpoints_by_host``는 `{<관리번호>: inventory/assets/<ns>/endpoints 문서}`다. 이름이 ``endpoint``인 Endpoint의
    주소·포트를 쓴다. 없으면 22나 호스트명으로 짐작하지 않고 실패한다(대체값 없음).
    ``skip_unregistered``면 Endpoint 문서 자체가 아직 없는 Asset은 경고와 함께 건너뛴다. 문서는 있는데 ``endpoint``가 없거나
    주소·포트가 잘못된 것은 잘못 등록된 것이라 그대로 실패한다.
    """
    docs = endpoints_by_host or {}
    targets: list[str] = []
    missing: list[str] = []
    for name in roster:
        if skip_unregistered and not docs.get(name):
            Display().warning(
                f"서버 도달성 검사 대상에서 뺐습니다: {name}의 Endpoint 문서(inventory/assets/{name}/endpoints)가 아직 없습니다"
            )
            continue
        ep = (docs.get(name) or {}).get(endpoint)
        port = ep.get("port") if isinstance(ep, dict) else None
        if (
            not isinstance(ep, dict)
            or _blank(ep.get("address"))
            or isinstance(port, bool)
            or not re.fullmatch(r"[0-9]{1,5}", str(port).strip())
            or not 1 <= int(str(port).strip()) <= 65535  # noqa: PLR2004
        ):
            missing.append(name)
            continue
        targets.append(f"{str(ep['address']).strip()}:{int(str(port).strip())}")
    if missing:
        raise AnsibleFilterError(
            f"서버 도달성 대상을 만들 수 없습니다 — {endpoint} Endpoint가 없거나 주소·포트가 잘못된 Asset: {', '.join(missing)}"
        )
    return targets
