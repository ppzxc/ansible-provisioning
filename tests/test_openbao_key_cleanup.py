"""임시 개인키 정리 callback: 실행이 어떻게 끝나든 tempfile 태스크가 만든 `*_bao_*_key` 파일을 지운다(AC4 안전망)."""

from types import SimpleNamespace

import pytest
from ansible_collections.ppzxc.provisioning.plugins.callback.openbao_key_cleanup import CallbackModule, is_key_file


def _tempfile_result(path):
    return SimpleNamespace(_task=SimpleNamespace(action="ansible.builtin.tempfile"), _result={"path": str(path)})


@pytest.mark.spec("BAO-020")
def test_only_absolute_bao_key_files_count(tmp_path):
    assert is_key_file(str(tmp_path / "ansible.x_bao_admin_key"))
    assert is_key_file(str(tmp_path / "ansible.x_bao_boot_key"))
    assert is_key_file(str(tmp_path / "ansible.x_bao_hop_key"))
    assert not is_key_file(str(tmp_path / "ansible.x_other"))
    assert not is_key_file("relative_bao_admin_key")
    assert not is_key_file(None)


@pytest.mark.spec("BAO-020")
def test_stats_hook_removes_remembered_keys_and_their_askpass_helpers(tmp_path):
    key = tmp_path / "ansible.x_bao_admin_key"
    askpass = tmp_path / "ansible.x_bao_admin_key.askpass"
    other = tmp_path / "unrelated.txt"
    for f in (key, askpass, other):
        f.write_text("x")
    cb = CallbackModule()
    cb.v2_runner_on_ok(_tempfile_result(key))
    cb.v2_runner_on_ok(_tempfile_result(other))  # 키 파일이 아니면 기억하지 않는다
    cb.v2_playbook_on_stats(None)
    assert not key.exists() and not askpass.exists() and other.exists()


@pytest.mark.spec("BAO-020")
def test_other_tasks_are_ignored(tmp_path):
    key = tmp_path / "ansible.x_bao_admin_key"
    key.write_text("x")
    cb = CallbackModule()
    cb.v2_runner_on_ok(
        SimpleNamespace(_task=SimpleNamespace(action="ansible.builtin.copy"), _result={"path": str(key)})
    )
    cb.v2_playbook_on_stats(None)
    assert key.exists()
