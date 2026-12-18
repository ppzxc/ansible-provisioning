"""Host Agents 대상 해석 lookup. 규칙은 module_utils/host_agents_roster.py에 있다(이 파일은 얇은 어댑터)."""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase
from ansible_collections.ppzxc.provisioning.plugins.module_utils import host_agents_roster as core
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_reader import Reader, display

DOCUMENTATION = r"""
name: host_agents_roster
author: ppzxc
short_description: Host Agents 대상 호스트와 서버 도달성 검사 대상
description:
  - C(target_hosts) 토큰(호스트 이름, 인벤토리 그룹 이름, C(all))을 풀어 호스트마다 C(enabled)·C(tcpcheck)·C(o2_health_checker)를 해석한다.
  - 결과의 C(checker)는 검사 호스트 이름(없으면 빈 문자열)이다. C(o2_health_checker)가 true인 호스트가 2대 이상이면 실패한다.
  - 우선순위는 env(C(env), C(env_tcpcheck_excluded)) > OpenBao Asset 문서의 C(host_agents) > 인벤토리 그룹이다.
  - C(openbao)가 true면 C(inventory/metadata/assets/)를 목록으로 읽고 각 Asset 문서를 한 번씩 읽는다. 시크릿은 읽지 않는다.
options:
  _terms:
    description: target_hosts 토큰 목록.
    required: true
  openbao:
    description: true면 OpenBao Asset 문서를 읽는다. false면 env와 인벤토리 그룹만 쓴다.
    type: bool
    default: false
  list_assets:
    description: openbao가 true일 때 Asset 이름 목록(list)도 읽는다. list 권한이 없는 계열은 false로 두고 인벤토리·토큰이 가리킨 이름만 읽는다.
    type: bool
    default: true
  groups:
    description: 인벤토리 그룹(이름 -> 호스트 목록). 토큰이 그룹 이름이면 풀어 쓴다.
    type: dict
    default: {}
  servers:
    description: 인벤토리 C(servers) 그룹(대상 후보).
    type: list
    default: []
  excluded:
    description: 인벤토리 C(host_agents_excluded) 그룹.
    type: list
    default: []
  tcpcheck_excluded:
    description: 인벤토리 C(tcpcheck_excluded) 그룹.
    type: list
    default: []
  env:
    description: Extra variable C(host_agents_roster). 호스트 -> C({enabled, tcpcheck, o2_health_checker}) 부분 재정의.
    type: dict
    default: {}
  env_tcpcheck_excluded:
    description: Extra variable C(host_agents_tcpcheck_excluded). env 층의 C(tcpcheck:false).
    type: list
    default: []
  checker:
    description: 인벤토리 변수 C(host_agents_o2_health_checker)(호스트 이름 하나). 인벤토리 층의 C(o2_health_checker:true).
    type: str
    default: ""
"""


class LookupModule(LookupBase):  # type: ignore[misc]
    def run(self, terms: list[Any], variables: dict[str, Any] | None = None, **kwargs: Any) -> list[Any]:
        groups = kwargs.get("groups") or {}
        servers = list(kwargs.get("servers") or [])
        excluded = list(kwargs.get("excluded") or [])
        tcpcheck_excluded = list(kwargs.get("tcpcheck_excluded") or [])
        env = kwargs.get("env") or {}
        env_tcpcheck_excluded = list(kwargs.get("env_tcpcheck_excluded") or [])
        checker = str(kwargs.get("checker") or "").strip()
        tokens = [str(t).strip() for t in terms if str(t).strip()]

        # 문서를 읽을 후보: OpenBao의 모든 Asset과 인벤토리·env·토큰이 이름으로 건드린 호스트
        names = set(servers) | set(excluded) | set(tcpcheck_excluded) | set(env) | set(env_tcpcheck_excluded)
        names |= {checker} - {""}
        names |= {n for t in tokens for n in (groups.get(t) or [t]) if t != "all"}
        docs: dict[str, Any] = {}
        try:
            if kwargs.get("openbao"):
                reader = Reader(variables or {}, self._templar)
                if kwargs.get("list_assets", True):
                    names |= set(core.asset_names(reader.list_keys("inventory", core.DOC_PREFIX)))
                docs = core.read_docs(reader, sorted(names))
            roster = core.resolve_roster(
                sorted(names),
                docs,
                env=env,
                servers=servers,
                excluded=excluded,
                tcpcheck_excluded=tcpcheck_excluded,
                env_tcpcheck_excluded=env_tcpcheck_excluded,
                checker=checker,
            )
        except core.RosterError as exc:
            display.error(str(exc))
            raise AnsibleError(str(exc)) from None
        hosts = roster["hosts"]
        targets, skipped = core.select_targets(tokens, groups, hosts)
        return [
            {
                "hosts": hosts,
                "targets": targets,
                "skipped": skipped,
                "checker": roster["checker"],
                "tcpcheck": sorted(n for n, h in hosts.items() if h["enabled"] and h["tcpcheck"]),
            }
        ]
