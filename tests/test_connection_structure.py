"""접속 해석 플레이북의 구조 계약 (Spec #511 / Ticket-12, #523). 빠른 정적 검사.

동작은 `test_connection_resolution.py`(통합)와 `test_openbao_connection.py`(결정 규칙)가 본다. 여기서는 진입점 모양,
임시 키 처리의 check_mode, 폐지한 손잡이가 없는지, common 역할의 키 재배포 방지(COMMON-015)만 본다.
"""

import pytest
import yaml
from _helpers import ROOT_DIR, flat_tasks, load_yaml

RESOLVE = ROOT_DIR / "playbooks" / "common" / "resolve_connection.yml"
CLEANUP = ROOT_DIR / "playbooks" / "common" / "cleanup_connection.yml"
ENTRY = ROOT_DIR / "playbooks" / "host_agents.yml"

IMPORT = "ansible.builtin.import_playbook"
OLD_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOldKeyBlob old@laptop"
NEW_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINewKeyBlob new@laptop"


@pytest.mark.spec("BAO-020")
def test_controller_plays_never_escalate_privileges():
    for path in (RESOLVE, CLEANUP):
        play = load_yaml(path)[0]
        assert play["connection"] == "local" and play["become"] is False


STAGE = ROOT_DIR / "playbooks" / "common" / "stage_ssh_key.yml"


@pytest.mark.spec("BAO-020")
def test_controller_credential_tasks_run_in_check_mode_too():
    for task in flat_tasks(load_yaml(STAGE)):
        if not ({"ansible.builtin.set_fact", "ansible.builtin.fail"} & set(task)) and "block" not in task:
            assert task.get("check_mode") is False, task["name"]
    for task in load_yaml(CLEANUP)[0]["tasks"]:
        assert task.get("check_mode") is False, task["name"]
    plays = list(flat_tasks(load_yaml(RESOLVE)[0]["tasks"]))
    probe = next(t for t in plays if t.get("name") == "Probe SSH connection using primary admin user credentials")
    assert probe.get("check_mode") is False


@pytest.mark.spec("BAO-020")
def test_key_staging_is_one_helper_used_for_admin_bootstrap_and_hops_and_passphrase_is_not_in_argv():
    text = RESOLVE.read_text(encoding="utf-8")
    assert text.count("ansible.builtin.include_tasks: stage_ssh_key.yml") == 3
    assert "ansible.builtin.tempfile" not in text and "ssh-keygen" not in text
    stage = STAGE.read_text(encoding="utf-8")
    assert stage.count("ansible.builtin.tempfile") == 1 and stage.count("ssh-keygen") >= 1
    assert " -P " not in stage and "SSH_ASKPASS_REQUIRE" in stage
    paths = flat_tasks(load_yaml(STAGE))
    record = next(
        i for i, t in enumerate(flat_tasks(load_yaml(STAGE))) if t["name"].startswith("Record the temporary key path")
    )
    write = next(
        i for i, t in enumerate(flat_tasks(load_yaml(STAGE))) if t["name"].startswith("Write the SSH private key")
    )
    assert record < write  # 경로를 먼저 남긴다(뒤 단계가 실패해도 cleanup이 지운다)
    assert all(
        t.get("no_log") is True
        for t in paths
        if t["name"].startswith(("Write the SSH private key", "Remove the passphrase"))
    )


@pytest.mark.spec("BAO-021")
def test_tasks_that_carry_secrets_are_no_log():
    tasks = {t["name"]: t for t in list(flat_tasks(load_yaml(RESOLVE)[0]["tasks"]))}
    for name in (
        "Acquire the OpenBao client token once for the whole play",
        "Resolve the Asset document, admin and bootstrap connections in one pass",
        "Take apart the resolution bundle (Asset document, access names, connections, secret-free summaries) and drop it",
        "Configure connection parameters from the active connection",
    ):
        assert tasks[name].get("no_log") is True, name


@pytest.mark.spec("BAO-014")
def test_the_connection_is_resolved_by_one_lookup_per_host_not_by_repeated_lookups():
    """호스트당 해석은 lookup 하나다(같은 문서를 요약·전체·관리 계정마다 다시 읽지 않는다)."""
    text = RESOLVE.read_text(encoding="utf-8")
    assert text.count("lookup('ppzxc.provisioning.openbao_host_connection'") == 1
    for retired in ("lookup('openbao_connection'", "_primary_admin_user"):
        assert retired not in text, retired


@pytest.mark.spec("BAO-014")
def test_the_secret_bearing_resolution_bundle_is_taken_apart_and_emptied_in_one_task():
    tasks = list(flat_tasks(load_yaml(RESOLVE)[0]["tasks"]))
    take = next(t for t in tasks if t["name"].startswith("Take apart the resolution bundle"))
    facts = take["ansible.builtin.set_fact"]
    assert facts["_host_res"] == {} and take["no_log"] is True
    assert {"_admin_conn", "_boot_conn", "_admin_summary", "_boot_summary", "_asset_doc"} <= set(facts)
    before = tasks[: tasks.index(take)]
    assert [
        t for t in before if "_host_res" in yaml.safe_dump(t) and not t["name"].startswith("Resolve the Asset document")
    ] == []
    assert "_host_res" not in yaml.safe_dump(tasks[tasks.index(take) + 1 :])


@pytest.mark.spec("BAO-013")
@pytest.mark.spec("BAO-017")
def test_the_ssh_options_are_built_once_and_both_the_probe_and_the_common_args_use_them():
    """ProxyCommand와 구식 알고리즘은 한 builder(openbao_ssh_options)에서 나온다. 프로브와 접속 인자가 그 목록을 같이 쓴다."""
    text = RESOLVE.read_text(encoding="utf-8")
    assert text.count("openbao_ssh_options(") == 1
    assert "openbao_ssh_proxy_command" not in text and "openbao_ssh_common_args" not in text
    assert "ssh-rsa" not in text  # 옵션 문자열은 module_utils 한 곳에만 있다
    tasks = {t["name"]: t for t in flat_tasks(load_yaml(RESOLVE)[0]["tasks"])}
    assert (
        "_ssh_options"
        in tasks["Probe SSH connection using primary admin user credentials"]["ansible.builtin.command"]["argv"]
    )
    assert (
        "_ssh_options"
        in tasks["Derive the ansible_ssh_common_args from those options"]["ansible.builtin.set_fact"][
            "_ssh_common_args"
        ]
    )


def test_the_token_is_acquired_once_per_play():
    task = next(
        t
        for t in list(flat_tasks(load_yaml(RESOLVE)[0]["tasks"]))
        if t["name"].startswith("Acquire the OpenBao client token")
    )
    assert task["run_once"] is True


def test_the_playbook_has_no_retired_knobs_or_paths():
    text = RESOLVE.read_text(encoding="utf-8")
    for retired in (
        "openbao_namespace",
        "openbao_mount",
        "openbao_hosts_prefix",
        "openbao_users_prefix",
        "_local_openbao",
        "VAULT_NAMESPACE",
        "VAULT_MOUNT",
        "OPENBAO_",
        "target_admin_users",
        "BOOTSTRAP_USER",
        "bootstrap_user",
        "uri:",
        "_host_kv_dict",
        "/secret/",
        "users/",
    ):
        assert retired not in text, retired


@pytest.mark.spec("HAG-004")
def test_host_agents_imports_the_shared_connection_plays_with_the_always_tag():
    plays = [p for p in load_yaml(ENTRY) if IMPORT in p]
    assert [p[IMPORT] for p in plays] == ["common/resolve_connection.yml", "common/cleanup_connection.yml"]
    for p in plays:
        assert p["tags"] == ["always"]


def test_shared_connection_plays_take_their_hosts_from_connection_hosts_only():
    for path in (RESOLVE, CLEANUP):
        assert load_yaml(path)[0]["hosts"] == "{{ connection_hosts | default('all:!all') }}"


def test_remote_python_defaults_to_usr_bin_python3_and_only_the_validated_asset_key_overrides_it():
    task = next(
        t
        for t in list(flat_tasks(load_yaml(RESOLVE)[0]["tasks"]))
        if t["name"].startswith("Configure connection parameters")
    )
    assert "openbao_python_interpreter" in task["ansible.builtin.set_fact"]["ansible_python_interpreter"]
    assert "_access.python_interpreter" in task["ansible.builtin.set_fact"]["ansible_python_interpreter"]
    assert "ansible_python_interpreter" not in (load_yaml(RESOLVE)[0].get("vars") or {})
    assert "interpreter_python = auto_silent" in (ROOT_DIR / "ansible.cfg").read_text(encoding="utf-8")
