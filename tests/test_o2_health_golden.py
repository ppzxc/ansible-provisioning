"""OpenObserve 생존 타이머 템플릿 골든: 같은 가명 입력으로 이 컬렉션 롤이 렌더링한 결과가 infra-automation 결과와 바이트까지 같다.

골든(tests/golden/o2_health/)은 infra-automation(68f1421cae06)이 만든 것이다(생성: scripts/golden/render_o2_health.py, IA_PATH).
"""

from pathlib import Path

import pytest
from golden.render_o2_health import CASES, ROLE, ROOT, TEMPLATES, render_role

GOLDEN = ROOT / "tests" / "golden" / "o2_health"


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("rendered")
    render_role(ROLE, out, cwd=ROOT)
    return out


@pytest.mark.spec("MON-223")
@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("name", TEMPLATES)
def test_the_rendered_health_files_equal_the_infra_automation_golden(rendered: Path, case: str, name: str) -> None:
    assert (rendered / case / name).read_bytes() == (GOLDEN / case / name).read_bytes()
