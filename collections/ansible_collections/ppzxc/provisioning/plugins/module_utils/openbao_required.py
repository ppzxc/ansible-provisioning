"""``<역할>_openbao_required`` 선언이 읽은 문서에서 채워졌는지 보는 공용 규칙
(infra-automation filter_plugins/openbao_required.py).

의미가 다른 부분은 옵션으로 표현한다:

* ``scope``: ``required``면 선언을 돌고(읽지 못한 문서도 보고), ``docs``면 읽은 문서를 돈다(선언에 없는 문서는 키를 보지 않는다).
* ``missing_doc``: 문서가 없을 때 ``keys``(그 문서의 필수 키를 모두 보고), ``doc``(``<패턴>(문서 없음)`` 한 줄), ``skip``(건너뜀).
* ``blank``: 비었다고 보는 값. ``absent``(키가 없을 때만), ``none_empty``(None 또는 ''), ``blank``(None 또는 공백뿐인 문자열),
  ``falsy``(거짓인 값 전부).
* ``skip_plus``: ``+``가 든 패턴(호스트마다 읽는 문서)을 건너뛴다. ``host``를 주면 ``+``를 그 호스트로 바꿔 보고한다.
* ``fmt``: 한 줄의 모양. ``dot``(``<패턴>.<키>``), ``colon``(``<패턴>:<키>``), ``colon_space``(``<패턴>: <키>``).

결과에는 문서 경로 패턴과 키 이름만 있고 값은 없다.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ansible.errors import AnsibleFilterError

_FMT = {"dot": "{}.{}", "colon": "{}:{}", "colon_space": "{}: {}"}
_BLANK = ("absent", "none_empty", "blank", "falsy")


def _is_blank(value: Any, mode: str) -> bool:
    if mode == "none_empty":
        return value is None or value == ""
    if mode == "blank":
        return value is None or str(value).strip() == ""
    return not value  # falsy


def openbao_required_gaps(  # noqa: PLR0917 - Jinja 필터 인자는 위치 인자다
    docs: Mapping[str, Any] | None,
    required: Mapping[str, Any] | None,
    scope: str = "required",
    missing_doc: str = "keys",
    blank: str = "none_empty",
    skip_plus: bool = False,
    host: str | None = None,
    fmt: str = "dot",
) -> list[str]:
    if (
        scope not in ("required", "docs")
        or missing_doc not in ("keys", "doc", "skip")
        or fmt not in _FMT
        or blank not in _BLANK
    ):
        raise AnsibleFilterError("openbao_required_gaps 옵션이 올바르지 않습니다")
    docs, required = docs or {}, required or {}
    patterns = list(required) if scope == "required" else list(docs)
    out: list[str] = []
    for pattern in patterns:
        if skip_plus and "+" in pattern:
            continue
        shown = pattern.replace("+", host) if host else pattern
        doc = docs.get(pattern)
        if not isinstance(doc, dict):
            if missing_doc == "skip":
                continue
            if missing_doc == "doc":
                out.append(f"{shown}(문서 없음)")
                continue
            out.extend(_FMT[fmt].format(shown, key) for key in required.get(pattern) or [])
            continue
        for key in required.get(pattern) or []:
            gap = key not in doc if blank == "absent" else _is_blank(doc.get(key), blank)
            if gap:
                out.append(_FMT[fmt].format(shown, key))
    return out
