"""Host Agents 대상 해석(HAG-005~008, 010~011). 호스트마다 `enabled`(수집·백업을 둘 다 적용하나), `tcpcheck`(서버 도달성 검사 대상인가),
`o2_health_checker`(검사하는 호스트인가)를 정한다.

우선순위는 호스트별·필드별로 env(Extra variable ``host_agents_roster``, ``host_agents_tcpcheck_excluded``) > OpenBao Asset 문서의
``host_agents`` 객체 > 인벤토리 그룹(``servers`` 중 ``host_agents_excluded``가 아닌 것, ``tcpcheck_excluded``)이다. 문서에 객체가 없으면 인벤토리
그룹이 정한다(전환 기간). ``tcpcheck``의 마지막 기본은 true다. ``o2_health_checker``의 인벤토리 층은 변수
``host_agents_o2_health_checker``가 가리키는 호스트만 true이고 기본은 false다. 결과 true가 2대 이상이면 실패한다. ``resolve_roster``·``select_targets``는 입출력이 없는 순수 함수이고,
``read_docs``만 공용 Reader로 OpenBao를 읽는다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ansible_collections.ppzxc.provisioning.plugins.module_utils.precedence import first_set

DOC_PREFIX = "assets"
FIELDS = ("enabled", "tcpcheck", "o2_health_checker")


class RosterError(Exception):
    """잘못된 host_agents 객체나 env 재정의. 메시지에 호스트 이름이 든다."""


def _validate(name: str, value: Any, where: str, require_enabled: bool) -> list[str]:
    """host_agents 객체(또는 env 재정의) 하나의 문제 목록."""
    if not isinstance(value, Mapping):
        return [f"{name}: {where}는 객체여야 합니다"]
    problems = []
    if require_enabled and "enabled" not in value:
        problems.append(f"{name}: {where}.enabled가 없습니다")
    for key in FIELDS:
        if key in value and not isinstance(value[key], bool):
            problems.append(f"{name}: {where}.{key}는 true/false여야 합니다")
    unknown = sorted(set(value) - set(FIELDS))
    if unknown:
        problems.append(f"{name}: {where}에 알 수 없는 키가 있습니다({', '.join(map(str, unknown))})")
    return problems


def resolve_roster(
    names: Sequence[str],
    docs: Mapping[str, Mapping[str, Any]],
    *,
    env: Mapping[str, Any] | None = None,
    servers: Sequence[str] = (),
    excluded: Sequence[str] = (),
    tcpcheck_excluded: Sequence[str] = (),
    env_tcpcheck_excluded: Sequence[str] = (),
    checker: str = "",
) -> dict[str, Any]:
    """``{hosts, checker}``. ``hosts``는 ``names`` 각각의 필드 값과 ``<필드>_source``, ``checker``는 검사 호스트 이름(없으면 빈 문자열).

    ``checker``(인자)는 인벤토리 변수 ``host_agents_o2_health_checker``다. 잘못된 입력은 RosterError로 모아서 낸다.
    """
    env = env or {}
    problems: list[str] = []
    hosts: dict[str, dict[str, Any]] = {}
    for name in names:
        doc_ha: Any = docs.get(name, {}).get("host_agents")
        has_doc = "host_agents" in docs.get(name, {})
        if has_doc:
            problems += _validate(name, doc_ha, "host_agents", require_enabled=True)
        if name in env:
            problems += _validate(name, env[name], "host_agents_roster", require_enabled=False)
        if problems and any(p.startswith(f"{name}:") for p in problems):
            continue
        env_ha: Mapping[str, Any] = env.get(name) or {}
        doc_ha = doc_ha if has_doc else {}

        enabled, enabled_source = first_set(
            [("env", env_ha.get("enabled")), ("openbao", doc_ha.get("enabled"))],
            ("inventory", name in servers and name not in excluded),
        )
        tcpcheck, tcpcheck_source = first_set(
            [
                ("env", False if name in env_tcpcheck_excluded else env_ha.get("tcpcheck")),
                ("openbao", doc_ha.get("tcpcheck")),
                ("inventory", False if name in tcpcheck_excluded else None),
            ],
            ("default", True),
        )
        o2, o2_source = first_set(
            [
                ("env", env_ha.get("o2_health_checker")),
                ("openbao", doc_ha.get("o2_health_checker")),
                ("inventory", True if name == checker else None),
            ],
            ("default", False),
        )
        hosts[name] = {
            "enabled": enabled,
            "tcpcheck": tcpcheck,
            "o2_health_checker": o2,
            "enabled_source": enabled_source,
            "tcpcheck_source": tcpcheck_source,
            "o2_health_checker_source": o2_source,
        }
    checkers = sorted(n for n, h in hosts.items() if h["o2_health_checker"])
    if len(checkers) > 1:
        problems.append(f"검사 호스트(o2_health_checker)는 한 대여야 합니다({', '.join(checkers)})")
    problems += [
        f"{n}: 검사 호스트(o2_health_checker)인데 enabled가 아니라 tcp_check·헬스 타이머가 어느 호스트에도 붙지 않습니다"
        for n in checkers
        if not hosts[n]["enabled"]
    ]
    if problems:
        raise RosterError("Host Agents 대상 해석 실패 — " + "; ".join(problems))
    return {"hosts": hosts, "checker": checkers[0] if checkers else ""}


def select_targets(
    tokens: Sequence[str], groups: Mapping[str, Sequence[str]], hosts: Mapping[str, Mapping[str, Any]]
) -> tuple[list[str], list[str]]:
    """target_hosts 토큰(호스트 이름, 인벤토리 그룹 이름, ``all``)을 풀어 (대상, 건너뜀)을 낸다. 대상은 ``enabled``인 호스트다."""
    expanded: list[str] = []
    for token in tokens:
        if token == "all":
            expanded += sorted(hosts)
        elif token in groups:
            expanded += list(groups[token])
        else:
            expanded.append(token)
    ordered = list(dict.fromkeys(expanded))
    targets = [n for n in ordered if hosts.get(n, {}).get("enabled")]
    return targets, [n for n in ordered if n not in targets]


def asset_names(keys: Sequence[str]) -> list[str]:
    """KV v2 목록의 키(문서 ``a``, 폴더 ``a/``)에서 문서인 Asset 이름만 낸다. 폴더만 있는 항목(문서 없이 하위 문서만 있음)은 뺀다."""
    return sorted({k for k in keys if k and not k.endswith("/")})


def read_docs(reader: Any, names: Sequence[str]) -> dict[str, Any]:
    """``inventory/assets/<이름>`` 문서를 한 번씩 읽는다. 문서가 없으면 빈 맵이다(인벤토리 규칙으로 간다)."""
    return {n: reader.read(f"inventory/{DOC_PREFIX}/{n}", False) for n in names}
