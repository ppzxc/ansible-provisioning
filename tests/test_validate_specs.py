"""3-Way Spec 검증기: 스펙 표, 태스크 이름, 검증(pytest marker)이 1:1이 아니면 실패한다."""

from __future__ import annotations

from pathlib import Path

from validate_specs import validate

# 이 파일 자체가 검증기에 '검증'으로 읽히지 않게 marker 글자를 나눠 쓴다.
MARK = "@pytest.mark.sp" + "ec"
TASKS = "collections/ansible_collections/ppzxc/provisioning/roles/monitoring/tasks"


def _tree(tmp_path: Path, doc: str, task: str, test: str) -> Path:
    (tmp_path / "docs/spec").mkdir(parents=True)
    (tmp_path / "docs/spec/x.md").write_text(doc)
    (tmp_path / TASKS).mkdir(parents=True)
    (tmp_path / TASKS / "main.yml").write_text(task)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_x.py").write_text(test)
    return tmp_path


def test_matching_doc_task_and_test_pass(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        "| `MON-001` | `Do it` | x |\n",
        '- name: "[MON-001] Do it"\n',
        f'{MARK}("MON-001")\n',
    )
    assert validate(root) == []


def test_each_missing_leg_is_reported(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        "| `MON-001` | `Do it` | x |\n| `MON-002` | `Other` | x |\n",
        '- name: "[MON-001] Renamed"\n- name: "[MON-003] Orphan"\n',
        f'{MARK}("MON-009")\n',
    )
    text = "\n".join(validate(root))
    assert "NAME MISMATCH] MON-001" in text
    assert "MISSING IN CODE] MON-002" in text
    assert "MISSING IN DOCS] MON-003" in text
    assert "NO VERIFY] MON-001" in text
    assert "UNKNOWN VERIFY] MON-009" in text


def test_a_suffixed_id_is_matched_one_to_one(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        "| `MON-004-CONF` | `Deploy it` | x |\n",
        '- name: "[MON-004-CONF] Deploy it"\n',
        f'{MARK}("MON-004-CONF")\n',
    )
    assert validate(root) == []
