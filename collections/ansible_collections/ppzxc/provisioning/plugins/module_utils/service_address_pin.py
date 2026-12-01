"""Service Address Pin 규칙: 선언 검증과 도달 확인 대상 계산(순수 함수, 필터가 얇게 감싼다)."""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

_KEYS = {"name", "address"}


def _service_urls(services: Mapping[str, Any]) -> list[tuple[str, str, int]]:
    """(소문자 호스트 이름, 스킴, 포트) — 해석된 Service URL마다 하나."""
    out = []
    for doc in services.values():
        parts = urlsplit(str((doc or {}).get("url", "")))
        if parts.hostname and parts.scheme in ("http", "https"):
            out.append((parts.hostname.lower(), parts.scheme, parts.port or (443 if parts.scheme == "https" else 80)))
    return out


def _is_ip_literal(value: Any) -> bool:
    if not isinstance(value, str) or "%" in value:  # 영역 ID(%eth0)는 hosts 파일에 쓸 수 없다
        return False
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def pin_errors(pins: Any, services: Mapping[str, Any]) -> list[str]:
    """선언이 잘못된 이유 목록(비면 통과). 이름은 Service URL의 호스트 이름, 주소는 IP 리터럴이어야 한다."""
    if not isinstance(pins, list):
        return ["service address pins must be a list of {name, address}"]
    hosts = {h for h, _, _ in _service_urls(services)}
    errors: list[str] = []
    seen: dict[str, str] = {}
    for i, pin in enumerate(pins):
        if not isinstance(pin, Mapping) or set(pin) != _KEYS:
            errors.append(f"pin #{i} must be a mapping with exactly name and address")
            continue
        name, address = pin["name"], pin["address"]
        if not isinstance(name, str) or name.lower() not in hosts:
            errors.append(f"pin #{i} name {name!r} is not a host name of the resolved Service URLs ({sorted(hosts)})")
            continue
        if not _is_ip_literal(address):
            errors.append(f"pin #{i} address {address!r} is not an IP literal")
            continue
        if seen.setdefault(name.lower(), address) != address:
            errors.append(f"pin #{i} name {name!r} is declared with two different addresses")
    return errors


def probe_targets(pins: list[Mapping[str, str]], services: Mapping[str, Any]) -> list[dict[str, str]]:
    """도달 확인 대상: 이름이 같은 Service URL마다 origin과 curl --resolve 값(이름:포트:선언한 주소)."""
    targets = []
    for pin in pins:
        name = pin["name"].lower()
        addr = f"[{pin['address']}]" if ":" in pin["address"] else pin["address"]
        for host, scheme, port in _service_urls(services):
            if host == name:
                default = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
                targets.append(
                    {"url": f"{scheme}://{host}{'' if default else f':{port}'}/", "resolve": f"{host}:{port}:{addr}"}
                )
    return targets


_BEGIN = "# BEGIN ppzxc.provisioning service-address-pin"
_END = "# END ppzxc.provisioning service-address-pin"


def hosts_content(current: str | None, pins: list[Mapping[str, str]]) -> str:
    """raw 경로용: blockinfile과 같은 결과의 hosts 파일 전체 내용(블록 교체·끝에 추가·삭제)."""
    if current is None:
        if pins:
            raise ValueError("hosts file is unreadable")
        return ""
    lines = current.splitlines()
    at = lines.index(_BEGIN) if _BEGIN in lines else len(lines)
    if _BEGIN in lines and _END in lines[at:]:
        del lines[at : lines.index(_END, at) + 1]
    block = [_BEGIN, *(f"{p['address']} {p['name']}" for p in pins), _END] if pins else []
    lines[at:at] = block
    return "\n".join(lines) + "\n" if lines else ""
