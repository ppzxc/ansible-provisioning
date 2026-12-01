"""OS 프로브 해석·로그 글롭·리소스 속성의 순수 규칙(ADR-0006).

원격 호스트 없이 시험할 수 있게 규칙은 여기 두고, 필터(`filter/host_agents.py`)는 얇은 어댑터다.

* OS 프로브: raw 프로브 출력을 `host_agents_os_*` 팩트와 경로(`legacy_el6`/`legacy_el7`/`modern`)로 바꾼다.
* 글롭: 로그 경로 글롭 -> 앵커 정규식(수집기 표현식에 이스케이프 없이 넣는다).
* 리소스 속성: 모든 로그·메트릭에 붙는 호스트 속성(`MON-036`~`MON-038`).
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

OS_MARKER = "__HOST_AGENTS_OS_RELEASE__"
REDHAT_MARKER = "__HOST_AGENTS_REDHAT_RELEASE__"
UNAME_MARKER = "__HOST_AGENTS_UNAME_M__"
MACHINE_ID_MARKER = "__HOST_AGENTS_MACHINE_ID__"
TIMEZONE_MARKER = "__HOST_AGENTS_TIMEZONE__"
CONNTRACK_MARKER = "__HOST_AGENTS_CONNTRACK__"
_MARKERS = (OS_MARKER, REDHAT_MARKER, UNAME_MARKER, MACHINE_ID_MARKER, TIMEZONE_MARKER, CONNTRACK_MARKER)
# zoneinfo/ 아래 IANA 이름(Asia/Seoul, Etc/UTC). 그 밖의 값은 믿지 않는다.
_TIMEZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+)*$")

_LEGACY_PATHS = {"6": "legacy_el6", "7": "legacy_el7"}
_ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
_DISTRIBUTIONS = {
    "rocky": "Rocky",
    "ubuntu": "Ubuntu",
    "debian": "Debian",
    "centos": "CentOS",
    "rhel": "RedHat",
    "almalinux": "AlmaLinux",
    "ol": "OracleLinux",
    "fedora": "Fedora",
}
_REDHAT_LIKE = {"rhel", "centos", "rocky", "almalinux", "fedora", "ol"}
# CentOS 6에는 /etc/os-release가 없다: redhat-release 이름에서 os-release 스타일 ID를 만든다.
_REDHAT_NAME_IDS = (
    ("red hat", "rhel"),
    ("centos", "centos"),
    ("rocky", "rocky"),
    ("almalinux", "almalinux"),
    ("oracle", "ol"),
    ("fedora", "fedora"),
)
_MACHINE_ID = re.compile(r"^[0-9a-f]{32}$")
_DEBIAN_LIKE = {"debian", "ubuntu"}
ENVIRONMENTS = ("production", "staging", "development", "test")


def os_probe_cmd(_unused: str = "") -> str:
    """`parse_os_probe`가 읽는 raw 명령. 구역 표식으로 로그인 배너와 없는 파일(CentOS 6의 os-release 등)을 걸러낸다."""
    return (
        f"echo {OS_MARKER}; cat /etc/os-release 2>/dev/null; "
        f"echo {REDHAT_MARKER}; cat /etc/redhat-release 2>/dev/null; "
        f"echo {MACHINE_ID_MARKER}; cat /etc/machine-id 2>/dev/null; "
        f"echo {TIMEZONE_MARKER}; readlink /etc/localtime 2>/dev/null; cat /etc/sysconfig/clock 2>/dev/null; "
        f"echo {CONNTRACK_MARKER}; if test -r /proc/sys/net/netfilter/nf_conntrack_count "
        "&& test -r /proc/sys/net/netfilter/nf_conntrack_max; then echo present; else echo absent; fi; "
        f"echo {UNAME_MARKER}; uname -m"
    )


def _sections(stdout: str | None) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in (stdout or "").splitlines():
        stripped = line.strip()
        if stripped in _MARKERS:
            current = stripped
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return sections


def _os_release_dict(lines: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and re.match(r"^[A-Z_]+$", key.strip()):
            result[key.strip()] = value.strip().strip('"').strip("'")
    return result


def _timezone(lines: list[str]) -> str:
    """프로브의 호스트 타임존: /etc/localtime 링크 대상(systemd 계열), 없으면 /etc/sysconfig/clock의 ZONE=(CentOS 6).
    읽지 못하거나 평범한 존 이름이 아니면 빈 문자열이라 호출 쪽이 대체값과 경고로 처리한다."""
    zone = ""
    for raw in lines:
        line = raw.strip()
        if "zoneinfo/" in line and not line.startswith("#"):
            zone = line.split("zoneinfo/", 1)[1]
            break
    if not zone:
        for raw in lines:
            match = re.match(r"^ZONE\s*=\s*[\"']?([^\"']*)[\"']?\s*$", raw.strip())
            if match:
                zone = match.group(1)
                break
    return zone if _TIMEZONE.match(zone) else ""


def _first(lines: list[str]) -> str:
    return next((ln.strip() for ln in lines if ln.strip()), "")


def parse_os_probe(stdout: str | None) -> dict[str, Any]:
    """프로브 출력 -> `host_agents_os_*` 팩트 값(접두어 없이).

    OS 릴리스를 알아볼 수 없는 출력은 ValueError다. 분류하지 못한 호스트는 경로를 짐작하지 않고 실패한다.
    """
    sections = _sections(stdout)
    os_rel = _os_release_dict(sections.get(OS_MARKER, []))
    redhat_line = _first(sections.get(REDHAT_MARKER, []))
    uname = _first(sections.get(UNAME_MARKER, []))
    machine_id = _first(sections.get(MACHINE_ID_MARKER, [])).lower()
    conntrack = _first(sections.get(CONNTRACK_MARKER, [])) == "present"
    if not _MACHINE_ID.match(machine_id):
        machine_id = ""

    if not os_rel and not redhat_line:
        raise ValueError("OS probe returned neither /etc/os-release nor /etc/redhat-release")

    ids = {os_rel.get("ID", "").lower()} | set(os_rel.get("ID_LIKE", "").lower().split())
    if redhat_line or ids & _REDHAT_LIKE:
        family = "RedHat"
    elif ids & _DEBIAN_LIKE:
        family = "Debian"
    else:
        raise ValueError(f"unsupported OS (ID={os_rel.get('ID', '')!r}): only RedHat and Debian families are handled")

    match = re.match(r"^(?P<name>.+?)\s+(?:Linux\s+)?release\s+(?P<version>\d+(?:\.\d+)*)", redhat_line)
    version = match.group("version") if match else os_rel.get("VERSION_ID", "")
    major = version.split(".")[0] if version else ""

    os_id = os_rel.get("ID", "").lower()
    if os_id in _DISTRIBUTIONS:
        distribution = _DISTRIBUTIONS[os_id]
    elif match:
        distribution = match.group("name").split()[0]
    else:
        distribution = os_rel.get("NAME", os_id)

    if os_id:
        os_name = os_id
    elif match:
        lowered = match.group("name").lower()
        os_name = next((ident for prefix, ident in _REDHAT_NAME_IDS if lowered.startswith(prefix)), lowered.split()[0])
    else:
        os_name = ""

    # redhat-release가 있는 RedHat 계열 6/7만 legacy 경로를 탄다.
    path = _LEGACY_PATHS.get(major, "modern") if (family == "RedHat" and redhat_line) else "modern"

    return {
        "path": path,
        "family": family,
        "distribution": distribution,
        "os_id": os_name,
        "machine_id": machine_id,
        "timezone": _timezone(sections.get(TIMEZONE_MARKER, [])),
        "conntrack": conntrack,
        "version": version,
        "major_version": major,
        "arch": _ARCH.get(uname, uname),
        "type": "linux",
        "description": os_rel.get("PRETTY_NAME") or redhat_line,
    }


def apply_raw_override(detected: str, major: str, flag: Any) -> str:
    """인벤토리 `raw_provisioning_path`(참/거짓)가 있으면 자동 판별 경로보다 우선한다(ADR-0005 §2.5).

    비어 있거나 `None`이면 자동 판별을 그대로 쓴다. 거짓이면 modern, 참이면 CentOS 6/7 raw 경로다.
    참인데 릴리스가 CentOS 6/7이 아니면 짐작하지 않고 ValueError다.
    """
    text = "" if flag is None else str(flag).strip().lower()
    if text in ("", "none"):
        return detected
    if text not in ("true", "1", "yes"):
        return "modern"
    if major in _LEGACY_PATHS:
        return _LEGACY_PATHS[major]
    raise ValueError(f"raw_provisioning_path is true but the release major version {major!r} is not CentOS 6 or 7")


# 글리브 의미(문자 클래스·중괄호)를 옮기지 않는 문자와, 수집기에 넘길 따옴표 리터럴을 깨는 문자(따옴표·역슬래시)는 먼저 거부한다.
_GLOB_UNSUPPORTED = re.compile(r"[\[\]{}\\^\"']")


def glob_regex(path: Any) -> str:
    """로그 경로 글롭(`*`, `**`, `?`만)의 앵커 정규식. 결과에 역슬래시가 없다: 나머지 특수문자는 한 글자 클래스가 된다."""
    text = str(path)
    if _GLOB_UNSUPPORTED.search(text):
        raise ValueError(f"unsupported glob syntax in {text!r}")
    out = ["^"]
    i = 0
    while i < len(text):
        ch = text[i]
        if text.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif re.match(r"[A-Za-z0-9/_-]", ch):
            out.append(ch)
        else:
            out.append("[" + ch + "]")
        i += 1
    out.append("$")
    return "".join(out)


def resource_attributes(hostname: Any, environment: Any, os_facts: Any, ip: Any = None) -> dict[str, Any]:
    """호스트 한 대의 로그·메트릭에 붙는 리소스 속성(ADR-0006 §2.3).

    `{'attributes': {...}, 'errors': [...], 'omitted': [...]}`. `deployment.environment.name`은 필수이고 ENVIRONMENTS 안이어야
    한다(없거나 철자가 틀리면 조용히 대체하지 않고 오류). `host.id`(/etc/machine-id 없음)와 `host.ip`(인벤토리 `ip` 없음·형식 오류)는
    빼고 `omitted`에 이름을 남겨 호출 쪽이 경고하게 한다.
    """
    facts = os_facts if isinstance(os_facts, dict) else {}
    errors: list[str] = []
    omitted: list[str] = []
    env = "" if environment is None else str(environment).strip()
    if env not in ENVIRONMENTS:
        problem = "누락" if not env else f"값 {env!r} 허용 안 됨"
        errors.append(
            f"host_agents_environment {problem}: {' | '.join(ENVIRONMENTS)} 중 하나여야 합니다"
            f" (역할 기본값 또는 Extra variables host_agents_environment) — 호스트 {hostname}"
        )
    attrs: dict[str, str] = {"host.name": str(hostname)}
    if facts.get("machine_id"):
        attrs["host.id"] = facts["machine_id"]
    else:
        omitted.append("host.id")
    ip_text = "" if ip is None else str(ip).strip()
    try:
        attrs["host.ip"] = str(ipaddress.ip_address(ip_text))
    except ValueError:
        omitted.append("host.ip")
    for key, fact in (
        ("host.arch", "arch"),
        ("os.type", "type"),
        ("os.name", "os_id"),
        ("os.version", "version"),
        ("os.description", "description"),
    ):
        if facts.get(fact):
            attrs[key] = str(facts[fact])
    if env in ENVIRONMENTS:
        attrs["deployment.environment.name"] = env
    return {"attributes": attrs, "errors": errors, "omitted": omitted}
