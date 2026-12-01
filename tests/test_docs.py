"""운영 문서가 README만 보고 Semaphore 템플릿을 등록하고 Service Address Pin을 적용할 수 있을 만큼 갖췄는지 본다."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
GLOSSARY = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")

TEMPLATES = [
    "[에이전트] 수집·백업 에이전트 설치와 설정 (전체)",
    "[에이전트] 수집·백업 에이전트 설정만 재적용",
    "[에이전트] 백업 에이전트만 설치와 설정",
]
TERMS = [
    "Host Agents",
    "Host Agents Exclusion",
    "Host Agents Backup Only",
    "Raw Provisioning Path",
    "Envelope Parsing",
    "Service",
    "Endpoint",
    "Service Address Pin",
]


@pytest.mark.parametrize("name", TEMPLATES)
def test_readme_names_each_template(name: str) -> None:
    assert name in README


def test_readme_gives_tags_environment_and_preview() -> None:
    for token in (
        "--tags agents_config",
        "--tags backup",
        "--check --diff",
        "VAULT_ADDR",
        "VAULT_ROLE_ID",
        "VAULT_SECRET_ID",
    ):
        assert token in README, token


def test_readme_pin_order_undo_update_and_caveat() -> None:
    steps = ["허용 목록", "Service Address Pin을 선언", "수집·백업을 확인", "Endpoint", "공인 IP"]
    section = README[README.index("순서를 지킨다.") :]
    positions = [section.index(s) for s in steps]
    assert positions == sorted(positions)
    for token in ("host_agents_service_address_pins", "빈 목록", "tcp_check", "카나리"):
        assert token in README, token


@pytest.mark.parametrize("term", TERMS)
def test_glossary_has_term(term: str) -> None:
    assert re.search(rf"^\*\*{re.escape(term)}\*\*", GLOSSARY, re.M), term


def test_adr_and_inventory_docs_exist() -> None:
    adrs = sorted(p.name for p in (ROOT / "docs/adr").glob("*.md"))
    for kw in ("raw-provisioning", "host-agents", "envelope-parsing", "tcp-check", "container-app-telemetry"):
        assert any(kw in a for a in adrs), kw
    assert (ROOT / "docs/host-agents-deploy-inventory.md").is_file()
