"""인프라 상세 검사(공개 저장소): 실제처럼 보이는 IP·내부 호스트명·주소를 막고 문서용 가명은 통과시킨다.

이 파일 자체가 검사에 걸리지 않게 양성 예시는 조각을 이어 만든다.
"""

from __future__ import annotations

from pathlib import Path

from check_infra_details import scan_text

PRIVATE_IP = ".".join(["10", "20", "30", "40"])
PUBLIC_IP = ".".join(["8", "8", "4", "4"])
HOME_IP = ".".join(["192", "168", "0", "7"])
INTERNAL_HOST = "db01." + "corp"
MAIL = "ops" + "@" + "company-real.co.kr"


def test_rfc1918_public_and_internal_names_are_flagged() -> None:
    for text in (
        f"ansible_host: {PRIVATE_IP}",
        f"dns {PUBLIC_IP}",
        f"url: http://{HOME_IP}:8080/",
        f"host: {INTERNAL_HOST}",
        f"to: {MAIL}",
    ):
        assert scan_text(text, "x.yml"), text


def test_documentation_addresses_and_version_strings_pass() -> None:
    for text in (
        "ansible_host: 192.0.2.10 198.51.100.11 203.0.113.13",
        "ip=127.0.0.1/8 ip=2001:db8::10/64 fe80::1",
        "389-ds-base\t1.3.11.1-5.el7_9",
        "ansible-core==2.21.4 v1.2.3.4",
        "kernel=5.14.0-570.el9.x86_64",
        "to: ops@example.com, alert@example.net",
        "Co-Authored-By: Claude <noreply@anthropic.com>",
        "listen 0.0.0.0 mask 255.255.255.0",
    ):
        assert scan_text(text, "x.yml") == [], text


def test_inline_allow_marker_skips_a_line() -> None:
    assert scan_text(f"dns {PUBLIC_IP}  # infra-check: allow (public resolver in docs)", "x.yml") == []


def test_local_denylist_patterns_are_flagged(tmp_path: Path) -> None:
    assert scan_text("see host-zeta for details", "x.md", denylist=[r"host-zeta"])
