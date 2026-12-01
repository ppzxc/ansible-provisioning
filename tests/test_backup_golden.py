"""백업 골든: 같은 가명 입력으로 이 컬렉션 롤이 렌더링한 resticprofile 설정·일정이 infra-automation 결과와 바이트까지 같다.

골든(tests/golden/backup/)은 infra-automation(68f1421cae06)이 만든 것이다(생성: scripts/golden/render_backup.py, IA_PATH).
"""

from pathlib import Path

import pytest
from golden.render_backup import ROLE, ROOT, TEMPLATES, load_cases, render_role

GOLDEN = ROOT / "tests" / "golden" / "backup"


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("rendered")
    render_role(ROLE, out, cwd=ROOT)
    return out


@pytest.mark.spec("BAK-024")
@pytest.mark.parametrize("case", sorted(load_cases()))
@pytest.mark.parametrize("name", sorted(TEMPLATES.values()))
def test_the_rendered_backup_config_and_schedule_equal_the_infra_automation_golden(
    rendered: Path, case: str, name: str
) -> None:
    assert (rendered / case / name).read_bytes() == (GOLDEN / case / name).read_bytes()
