"""RAID·시각 동기 수집기 배포: 파일 권한·템플릿·스크립트가 infra-automation 골든(68f1421cae06)과 같고, 태그로 각각만 적용된다.

골든(tests/golden/host_status/)은 scripts/golden/render_host_status.py가 IA에서 만들었다(IA_PATH).
"""

import json
import re
import subprocess

import pytest
from golden.render_host_status import ROLE, ROOT, TEMPLATES, collect
from test_monitoring_role import ENTRY

GOLDEN = ROOT / "tests" / "golden" / "host_status"
EXPECTED = json.loads((GOLDEN / "files_and_modes.json").read_text(encoding="utf-8"))
TARGET = collect(ROLE)


@pytest.mark.parametrize(
    "task_id",
    [
        pytest.param("MON-230", marks=pytest.mark.spec("MON-230")),
        pytest.param("MON-231", marks=pytest.mark.spec("MON-231")),
        pytest.param("MON-232", marks=pytest.mark.spec("MON-232")),
        pytest.param("MON-233", marks=pytest.mark.spec("MON-233")),
        pytest.param("MON-234", marks=pytest.mark.spec("MON-234")),
        pytest.param("MON-240", marks=pytest.mark.spec("MON-240")),
        pytest.param("MON-241", marks=pytest.mark.spec("MON-241")),
        pytest.param("MON-242", marks=pytest.mark.spec("MON-242")),
        pytest.param("MON-243", marks=pytest.mark.spec("MON-243")),
        pytest.param("MON-250", marks=pytest.mark.spec("MON-250")),
        pytest.param("MON-251", marks=pytest.mark.spec("MON-251")),
        pytest.param("MON-252", marks=pytest.mark.spec("MON-252")),
        pytest.param("MON-253", marks=pytest.mark.spec("MON-253")),
        pytest.param("MON-254", marks=pytest.mark.spec("MON-254")),
        pytest.param("MON-260", marks=pytest.mark.spec("MON-260")),
        pytest.param("MON-261", marks=pytest.mark.spec("MON-261")),
        pytest.param("MON-262", marks=pytest.mark.spec("MON-262")),
        pytest.param("MON-263", marks=pytest.mark.spec("MON-263")),
    ],
)
def test_task_file_attributes_equal_the_golden_and_modes_are_four_digit_octal(task_id: str) -> None:
    got = TARGET["modes"][task_id]
    assert got == EXPECTED["modes"][task_id]
    for key in ("mode", "_raw_mode"):
        if key in got:
            assert re.fullmatch(r"0[0-7]{3}", got[key]), got[key]


def test_every_golden_task_exists_in_the_role_and_no_extra_id_appears() -> None:
    assert set(TARGET["modes"]) == set(EXPECTED["modes"])


@pytest.mark.parametrize("name", TEMPLATES)
def test_rendered_cron_and_logrotate_equal_the_golden(name: str) -> None:
    assert TARGET["templates"][name].encode() == (GOLDEN / name.removesuffix(".j2")).read_bytes()


def test_the_collector_scripts_are_byte_identical_to_the_golden_ones() -> None:
    assert TARGET["scripts"] == EXPECTED["scripts"]


def _tags(tag: str) -> set[str]:
    res = subprocess.run(
        ["ansible-playbook", str(ENTRY), "-i", str(ROOT / "inventory" / "hosts.yml"), "-e", "target_hosts=host-a"]
        + ["--list-tasks", "--tags", tag],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ROOT,
        timeout=120,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    return set(re.findall(r"\[(MON-\d+)\]", res.stdout))


@pytest.mark.spec("MON-230")
def test_tags_raid_applies_the_raid_collector_alone() -> None:
    ids = _tags("raid")
    assert {"MON-230", "MON-231", "MON-232", "MON-233", "MON-234"} <= ids
    assert not {i for i in ids if i.startswith(("MON-25", "MON-26"))}
    assert not {i for i in ids if i.startswith(("MON-00", "MON-01", "MON-05", "MON-06", "MON-22"))}


@pytest.mark.spec("MON-250")
def test_tags_time_sync_applies_the_time_sync_collector_alone() -> None:
    ids = _tags("time_sync")
    assert {"MON-250", "MON-251", "MON-252", "MON-253", "MON-254"} <= ids
    assert not {i for i in ids if i.startswith(("MON-23", "MON-24"))}
    assert not {i for i in ids if i.startswith(("MON-00", "MON-01", "MON-05", "MON-06", "MON-22"))}
