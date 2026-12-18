"""Backup role tasks that infra-automation did not test on their own: shared binary tasks (BAK-001/003/004/030/031),
endpoint guard (BAK-010), conditional paths (BAK-011), schedule tasks (BAK-040..045), directories, independence from the collector stage.

Helpers come from test_backup.py (templates rendered / tasks executed through a local playbook).
"""

import hashlib
import json
import re
import subprocess
import tarfile

import pytest
import yaml
from test_backup import ROLE, _run, _task, _tasks, _vars

ENTRY = ROLE.parents[5] / "playbooks" / "host_agents.yml"
ROLE_MAIN = ROLE / "tasks" / "main.yml"


@pytest.mark.spec("BAK-001")
def test_the_version_table_comes_from_agent_binary_and_the_assert_task_checks_the_pins(tmp_path):
    meta = yaml.safe_load((ROLE / "meta" / "main.yml").read_text(encoding="utf-8"))
    assert {"role": "ppzxc.provisioning.agent_binary"} in meta["dependencies"]
    role_vars = yaml.safe_load((ROLE / "vars" / "main.yml").read_text(encoding="utf-8"))
    assert not {"host_agents_versions", "host_agents_checksums"} & set(role_vars)
    task = _task("[BAK-001]")
    assert "always" in task["tags"]
    assert _run(tmp_path, [task], _vars()).returncode == 0
    bad = _vars(host_agents_versions={"default": {"restic": "9.9.9", "resticprofile": "0.33.1"}})
    assert _run(tmp_path, [task], bad).returncode != 0


@pytest.mark.spec("BAK-003")
@pytest.mark.spec("BAK-004")
@pytest.mark.spec("BAK-030")
@pytest.mark.spec("BAK-031")
def test_restic_and_resticprofile_use_the_shared_deliver_and_switch_tasks_with_the_pinned_table():
    restic, profile = _task("[BAK-003]"), _task("[BAK-004]")
    for task in (restic, profile):
        inc = task["ansible.builtin.include_role"]
        assert inc["name"] == "ppzxc.provisioning.agent_binary" and inc["tasks_from"] == "deliver"
        assert set(inc["apply"]["tags"]) == {"agents_install", "backup"}
        assert "host_agents_versions['default']" in str(task["vars"])
        assert "host_agents_checksums" in task["vars"]["_deliver_sha256"]
    assert restic["vars"]["_deliver_format"] == "bz2"
    assert restic["vars"]["_deliver_url"].endswith("_linux_{{ host_agents_os_arch }}.bz2")
    assert "no_self_update" in profile["vars"]["_deliver_url"]
    for prefix, binary in (("[BAK-030]", "restic"), ("[BAK-031]", "resticprofile")):
        sw = _task(prefix)
        assert sw["ansible.builtin.include_role"]["tasks_from"] == "switch"
        assert sw["vars"]["_deliver_binary"] == sw["vars"]["_deliver_agent"] == binary
        assert sw["vars"]["_deliver_handler"] == "Refresh backup tooling"
        assert f"host_agents_versions['default'].{binary}" in sw["vars"]["_deliver_version"]
    handlers = {h["name"] for h in yaml.safe_load((ROLE / "handlers" / "main.yml").read_text(encoding="utf-8"))}
    assert {"Refresh backup tooling", "Reload systemd for backup units"} <= handlers


GOOD = {"rustfs_endpoint": "https://rustfs.example.com:9000", "rustfs_bucket": "backup-prod-h1"}


@pytest.mark.spec("BAK-010")
@pytest.mark.parametrize(
    "over",
    [
        {"rustfs_endpoint": ""},
        {"rustfs_endpoint": "rustfs.example.com:9000"},
        {"rustfs_endpoint": "https://rustfs.example.com:9000/"},
        {"rustfs_bucket": "Backup_Prod"},
    ],
    ids=["empty", "no-scheme", "trailing-slash", "bad-bucket"],
)
def test_endpoint_and_bucket_are_validated_before_anything_is_written(tmp_path, over):
    assert _run(tmp_path, [_task("[BAK-010]")], _vars(**GOOD)).returncode == 0
    res = _run(tmp_path, [_task("[BAK-010]")], _vars(**{**GOOD, **over}))
    assert res.returncode != 0 and "rustfs_endpoint" in res.stdout + res.stderr


@pytest.mark.spec("BAK-011")
def test_a_conditional_standard_path_is_a_backup_source_only_when_it_exists(tmp_path):
    (tmp_path / "present").mkdir()
    names = ("[BAK-011]", "[BAK-012]")
    tasks = [{k: v for k, v in t.items() if k != "when"} for t in _tasks() if t.get("name", "").startswith(names)]
    out = tmp_path / "sources.json"
    tasks = [
        *tasks,
        {"ansible.builtin.copy": {"dest": str(out), "content": "{{ backup_sources | to_json }}"}},
    ]
    res = _run(
        tmp_path,
        tasks,
        _vars(
            backup_conditional_paths=[str(tmp_path / "present"), str(tmp_path / "absent")],
            host_agents_inputs={"backup_paths": ["/etc"], "backup_exclude_paths": []},
            host_agents_os_family="RedHat",
            host_agents_os_major_version="9",
        ),
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert json.loads(out.read_text()) == ["/etc", str(tmp_path / "present")]


@pytest.mark.spec("BAK-040")
@pytest.mark.spec("BAK-041")
@pytest.mark.spec("BAK-042")
@pytest.mark.spec("BAK-043")
@pytest.mark.spec("BAK-044")
@pytest.mark.spec("BAK-045")
def test_the_timer_is_enabled_on_systemd_hosts_and_the_cron_file_on_the_others():
    for prefix in ("[BAK-040]", "[BAK-041]"):
        t = _task(prefix)
        assert t["when"] == "not backup_use_cron | bool" and t["notify"] == "Reload systemd for backup units"
    assert _task("[BAK-044]")["when"] == "backup_use_cron | bool"
    assert _task("[BAK-045]")["ansible.builtin.file"]["state"] == "absent"
    assert _task("[BAK-042]")["ansible.builtin.meta"] == "flush_handlers"
    t = _task("[BAK-043]")
    assert t["ansible.builtin.systemd"] == {"name": "host-agents-backup.timer", "enabled": True, "state": "started"}
    assert "not ansible_check_mode" in t["when"]
    order = [t.get("name", "")[:9] for t in _tasks()]
    assert order.index("[BAK-041]") < order.index("[BAK-042]") < order.index("[BAK-043]")


@pytest.mark.spec("BAK-021")
@pytest.mark.spec("BAK-025")
def test_the_cache_and_result_directories_are_created_with_the_documented_modes():
    assert _task("[BAK-021]")["ansible.builtin.file"]["mode"] == "0700"
    t = _task("[BAK-025]")
    assert t["ansible.builtin.file"]["mode"] == "0755" and t["ansible.builtin.file"]["state"] == "directory"
    assert t["loop"] == ["{{ backup_log_dir }}", "{{ backup_state_dir }}"]


@pytest.mark.spec("BAK-012")
def test_backup_does_not_depend_on_the_collector_stage_and_every_block_is_gated_on_enable_backup():
    """No enable_otelcol condition: the backup role applies whether or not the collector stage runs."""
    text = ROLE_MAIN.read_text(encoding="utf-8")
    assert "enable_otelcol" not in text
    blocks = [b for b in yaml.safe_load(text) if "block" in b]
    assert blocks and all("enable_backup | bool" in str(b["when"]) for b in blocks)
    assert yaml.safe_load((ROLE / "defaults" / "main.yml").read_text(encoding="utf-8"))["enable_backup"] is True


def test_the_backup_role_runs_in_the_host_agents_apply_play_under_the_backup_tag():
    play = yaml.safe_load((ROLE.parents[5] / "playbooks" / "host_agents.yml").read_text(encoding="utf-8"))
    roles = next(p for p in play if p.get("name") == "Apply Host Agents")["roles"]
    names = [r["role"] for r in roles]
    assert names.index("ppzxc.provisioning.monitoring") < names.index("ppzxc.provisioning.backup")
    assert next(r for r in roles if r["role"] == "ppzxc.provisioning.backup")["tags"] == ["backup"]


@pytest.mark.spec("BAK-012")
@pytest.mark.parametrize(
    ("override", "expected"),
    [("", "s3:https://rustfs.example.com:9000/backup-prod-h1"), ("/var/lib/local-repo", "/var/lib/local-repo")],
    ids=["s3-bucket-root", "local-repo-test-seam"],
)
def test_the_repository_is_the_host_bucket_root_unless_the_local_test_seam_is_set(tmp_path, override, expected):
    out = tmp_path / "repo.txt"
    tasks = [
        {"ansible.builtin.set_fact": {"_backup_conditional": {"results": []}}},
        {k: v for k, v in _task("[BAK-012]").items() if k != "when"},
        {"ansible.builtin.copy": {"dest": str(out), "content": "{{ backup_repository }}"}},
    ]
    inputs = {"backup_paths": ["/etc"], "backup_exclude_paths": []}
    res = _run(
        tmp_path,
        tasks,
        _vars(
            **GOOD,
            backup_repository_override=override,
            host_agents_inputs=inputs,
            host_agents_os_family="RedHat",
            host_agents_os_major_version="9",
        ),
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert out.read_text() == expected


def _listed(tmp_path, tag):
    """BAK ids of the backup tasks the entry playbook would run under `--tags <tag>` (nothing is executed)."""
    res = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            str(ENTRY.parent.parent / "inventory" / "hosts.yml"),
            str(ENTRY),
            "-e",
            "target_hosts=host-a",
            "--tags",
            tag,
            "--list-tasks",
        ],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ENTRY.parent.parent,
        timeout=300,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    return set(re.findall(r"\[(BAK-\d{3})\]", res.stdout))


@pytest.mark.spec("BAK-003")
@pytest.mark.spec("BAK-050")
@pytest.mark.spec("BAK-052")
@pytest.mark.spec("BAK-061")
def test_config_only_runs_neither_install_nor_repo_init_nor_the_registration_event(tmp_path):
    config = _listed(tmp_path, "agents_config")
    assert {"BAK-024", "BAK-022"} <= config
    assert not config & {
        "BAK-003",
        "BAK-004",
        "BAK-030",
        "BAK-031",
        "BAK-040",
        "BAK-050",
        "BAK-051",
        "BAK-052",
        "BAK-060",
        "BAK-061",
    }
    backup = _listed(tmp_path, "backup")
    assert {"BAK-003", "BAK-004", "BAK-024", "BAK-043", "BAK-052", "BAK-061"} <= backup


@pytest.mark.spec("BAK-030")
@pytest.mark.spec("BAK-031")
def test_two_agents_delivered_first_are_each_switched_to_their_own_version(tmp_path):
    """restic and resticprofile are delivered back to back and switched later: the second delivery must not hijack the first switch."""
    releases = {}
    for name, version in (("alpha", "1.0.0"), ("beta", "2.0.0")):
        src = tmp_path / f"{name}-src"
        src.mkdir()
        exe = src / name
        exe.write_text(f"#!/bin/sh\necho {name}\n")
        exe.chmod(0o755)
        tar = tmp_path / f"{name}_{version}.tar.gz"
        with tarfile.open(tar, "w:gz") as t:
            t.add(exe, arcname=name)
        releases[name] = (version, tar, hashlib.sha256(tar.read_bytes()).hexdigest())

    def call(name, tasks_from):
        version, tar, sha = releases[name]
        return {
            "ansible.builtin.include_role": {"name": "ppzxc.provisioning.agent_binary", "tasks_from": tasks_from},
            "vars": {
                "_deliver_agent": name,
                "_deliver_binary": name,
                "_deliver_version": version,
                "_deliver_url": f"file://{tar}",
                "_deliver_sha256": sha,
                "_deliver_handler": "noop",
            },
        }

    ids = {"id -un": "owner", "id -gn": "group"}
    owner, group = (subprocess.run(c.split(), capture_output=True, text=True, check=False).stdout.strip() for c in ids)
    extra = {
        "host_agents_os_arch": "amd64",
        "host_agents_cache_dir": str(tmp_path / "cache"),
        "host_agents_install_root": str(tmp_path / "opt"),
        "host_agents_bin_dir": str(tmp_path / "bin"),
        "host_agents_owner": owner,
        "host_agents_group": group,
    }
    (tmp_path / "bin").mkdir()
    (tmp_path / "extra.yml").write_text(yaml.safe_dump(extra))
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "become": False,
        "tasks": [call("alpha", "deliver"), call("beta", "deliver"), call("alpha", "switch"), call("beta", "switch")],
        "handlers": [{"name": "noop", "ansible.builtin.debug": {"msg": "noop"}}],
    }
    (tmp_path / "pb.yml").write_text(yaml.safe_dump([play]))
    res = subprocess.run(
        ["ansible-playbook", "-i", "localhost,", str(tmp_path / "pb.yml"), "-e", f"@{tmp_path / 'extra.yml'}"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ROLE.parents[5],
        timeout=300,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "bin" / "alpha").readlink() == tmp_path / "opt" / "alpha" / "1.0.0" / "alpha"
    assert (tmp_path / "bin" / "beta").readlink() == tmp_path / "opt" / "beta" / "2.0.0" / "beta"
