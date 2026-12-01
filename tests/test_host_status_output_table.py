"""두 수집 스크립트의 JSON 출력 필드는 docs/spec/host_status_output.md의 고정 표와 같다(MON-270, MON-271).

OpenObserve Config(infra-automation)는 이 표를 출처로 쓴다. 필드가 늘거나 줄면 표를 먼저 고쳐야 한다.
"""

import re
import tempfile
from collections import defaultdict
from pathlib import Path

import pytest
import test_raid_status as raid
import test_time_sync as tsync
from _helpers import ROOT_DIR

DOC = ROOT_DIR / "docs" / "spec" / "host_status_output.md"
ROW = re.compile(r"^\| `(\w+)` \| ([^|]+?) \| (.+) \|$")


def _table(section: str) -> dict[str, set[str]]:
    """섹션 제목(`## ...`)으로 시작하는 표 -> {kind: 필드 집합}. `전체`는 그 섹션의 모든 kind에 적용된다."""
    text = DOC.read_text(encoding="utf-8")
    body = text.split(f"## {section}", 1)[1].split("\n## ", 1)[0]
    rows = [m.groups() for ln in body.splitlines() if (m := ROW.match(ln))]
    kinds = {k.strip() for _, kk, _ in rows for k in kk.split(",") if k.strip() != "전체"}
    by_kind: dict[str, set[str]] = defaultdict(set)
    for field, kk, _meaning in rows:
        for k in kinds if kk.strip() == "전체" else (x.strip() for x in kk.split(",")):
            by_kind[k].add(field)
    return dict(by_kind)


def _observed_raid() -> dict[str, set[str]]:
    seen: dict[str, set[str]] = defaultdict(set)
    runs = [raid._run(Path(tempfile.mkdtemp()), p.read_text()) for p in sorted(raid.FIXTURES.glob("*.txt"))]
    runs += [
        raid._run_storcli(Path(tempfile.mkdtemp()), p.read_text())
        for p in sorted(raid.STORCLI_FIXTURE.parent.glob("*.txt"))
    ]
    runs.append(raid._run(Path(tempfile.mkdtemp())))  # no_tool 한 줄
    for recs in runs:
        for r in recs:
            seen[r["kind"]] |= set(r)
    return dict(seen)


@pytest.mark.spec("MON-270")
def test_raid_collector_output_fields_equal_the_spec_table():
    table = _table("RAID 상태")
    observed = _observed_raid()
    # tool_status는 어떤 실행에도 나오고, 나머지 kind는 픽스처에 모두 있다
    assert (
        set(table) == set(observed) == {"controller", "logical_drive", "physical_drive", "cache_battery", "tool_status"}
    )
    for kind in table:
        assert observed[kind] == table[kind], (kind, observed[kind] ^ table[kind])


@pytest.mark.spec("MON-271")
def test_time_sync_collector_output_fields_equal_the_spec_table():
    table = _table("시각 동기")
    assert set(table) == {"time_sync"}
    for tools in ({"chronyc": (tsync._fixture("chronyc_tracking_rocky9_synced.txt"), 0)}, {}):
        rec = tsync._run(Path(tempfile.mkdtemp()), tools)
        assert set(rec) == table["time_sync"]
