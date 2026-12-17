"""otelcol 설정 골든: 같은 가명 입력으로 이 컬렉션 롤이 렌더링한 결과가 infra-automation 결과와 바이트까지 같다.

골든(tests/golden/otelcol/)은 infra-automation(68f1421cae06)이 만든 것이다(생성: scripts/golden/render_otelcol.py, IA_PATH).
이 컬렉션 롤에서 먼저 바뀐 규칙(APISIX 인그레스 잡음 규칙)이 든 골든은 이 롤 렌더링으로 갱신했다.
"""

from pathlib import Path

import pytest
from golden.render_otelcol import ROLE, ROOT, load_cases, render_role

GOLDEN = ROOT / "tests" / "golden" / "otelcol"


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("rendered")
    render_role(ROLE, out, cwd=ROOT)
    return out


@pytest.mark.spec("MON-004-CONF")
@pytest.mark.parametrize("case", sorted(load_cases()))
@pytest.mark.parametrize("name", ["config.yaml", "secrets.env"])
def test_the_rendered_collector_config_equals_the_infra_automation_golden(rendered: Path, case: str, name: str) -> None:
    assert (rendered / case / name).read_bytes() == (GOLDEN / case / name).read_bytes()
