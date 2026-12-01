"""Backup raw provisioning path for CentOS 6/7 (BAK-2xx, Ticket #9).

CentOS has no image here (ADR-0006 Seam 3), so the real ``tasks/legacy.yml`` runs under ansible-playbook on a local
connection with a fake ``scp``/``systemctl`` on PATH and every host path redirected into a temp dir. Structure tests pin
gates, tags and the BAK-2xx ids. Origin: infra-automation tests/test_host_agents_legacy_el6.py, _el7.py (backup parts).
Shared raw helpers (raw_provisioning upload, agent_binary raw_deliver/raw_switch) are tested in their own files.
"""

import bz2
import hashlib
import json
import shutil

import pytest
import test_host_agents_legacy_el7 as el7
import yaml
from golden.render_backup import ROOT, TEMPLATES, load_cases
from test_backup import ROLE as BAK

LEGACY = BAK / "tasks" / "legacy.yml"
MAIN = BAK / "tasks" / "main.yml"
GOLDEN = ROOT / "tests" / "golden" / "backup"
TPL = BAK / "templates"
RAW_BAK = [  # (task prefix, template) pushed by the raw path
    ("[BAK-204]", "restic.env.j2"),
    ("[BAK-207]", "host-agents-backup.logrotate.j2"),
    ("[BAK-208]", "profiles.yaml.j2"),
    ("[BAK-213]", "host-agents-backup.cron.j2"),
]


def _tasks(path):
    return list(el7._flat(el7._yaml(path)))


def _task(path, prefix):
    return next(t for t in _tasks(path) if t.get("name", "").startswith(prefix))


# --------------------------------------------------------------------------
# Rendering: the raw content is the modern golden, byte for byte
# --------------------------------------------------------------------------


@pytest.mark.spec("BAK-208")
@pytest.mark.spec("BAK-204")
@pytest.mark.spec("BAK-207")
@pytest.mark.spec("BAK-213")
@pytest.mark.parametrize("case", sorted(load_cases()))
def test_raw_rendered_backup_config_equals_the_modern_golden(tmp_path, case):
    """The raw tasks push lookup('template') output; it must equal tests/golden/backup (the modern path's golden)."""
    base = yaml.safe_load((BAK / "defaults" / "main.yml").read_text(encoding="utf-8"))
    names = {
        "profiles.yaml.j2": "profiles.yaml",
        "restic.env.j2": "restic.env",
        "host-agents-backup.cron.j2": "backup.cron",
        "host-agents-backup.logrotate.j2": "backup.logrotate",
    }
    assert {t for _, t in RAW_BAK} == set(names)
    tasks = [
        {
            "ansible.builtin.copy": {
                "content": "{{ lookup('ansible.builtin.template', '%s', rstrip=false) }}" % (TPL / t),
                "dest": str(tmp_path / out),
            }
        }
        for t, out in names.items()
    ]
    res = el7._play(tmp_path, tasks, {**base, **load_cases()[case]})
    assert res.returncode == 0, res.stdout + res.stderr
    for out in names.values():
        assert (tmp_path / out).read_bytes() == (GOLDEN / case / out).read_bytes(), out
    assert set(TEMPLATES.values()) >= set(names.values())


# --------------------------------------------------------------------------
# Structure
# --------------------------------------------------------------------------


@pytest.mark.spec("BAK-201")
@pytest.mark.spec("BAK-202")
def test_main_imports_legacy_behind_the_legacy_gate_and_derives_conditional_paths_by_raw_probe():
    main = el7._yaml(MAIN)
    imp = next(t for t in main if t.get("ansible.builtin.import_tasks") == "legacy.yml")
    assert imp["when"] == "host_agents_is_legacy | bool"
    assert main.index(imp) < main.index(
        next(b for b in main if b.get("name") == "Emit the inventory registration event")
    )
    probe, present = _task(MAIN, "[BAK-201]"), _task(MAIN, "[BAK-202]")
    assert probe["when"] == present["when"] == "host_agents_is_legacy | bool"
    assert probe["check_mode"] is False and probe["changed_when"] is False
    assert "raw_exists_cmd" in probe["ansible.builtin.raw"]
    assert _task(MAIN, "[BAK-011]")["when"] == "host_agents_os_path == 'modern'"


@pytest.mark.spec("BAK-001")
def test_legacy_deliver_and_switch_use_the_shared_agent_binary_and_raw_provisioning_roles():
    roles = set()
    for t in _tasks(LEGACY):
        for mod in ("ansible.builtin.include_role", "ansible.builtin.import_role"):
            if mod in t:
                roles.add((t[mod]["name"], t[mod]["tasks_from"]))
                if mod == "ansible.builtin.include_role":
                    assert t[mod]["apply"]["tags"], t["name"]
    assert roles == {
        ("ppzxc.provisioning.agent_binary", "raw_deliver"),
        ("ppzxc.provisioning.agent_binary", "raw_switch"),
        ("ppzxc.provisioning.raw_provisioning", "upload"),
    }
    assert not [t for t in _tasks(LEGACY) if "monitoring" in str(t.get("ansible.builtin.import_tasks", "")) + str(t)]
    for ident, binary in (("[BAK-209]", "restic"), ("[BAK-210]", "resticprofile")):
        v = _task(LEGACY, ident)["vars"]
        assert "host_agents_versions[host_agents_version_row]" in str(v)  # EL6 uses the legacy_el6 row
        assert v["_deliver_binary"] == binary


@pytest.mark.spec("BAK-203")
def test_legacy_blocks_keep_the_modern_tag_split_and_repo_init_stays_out_of_config():
    blocks = {b["name"]: set(b["tags"]) for b in el7._yaml(LEGACY) if "block" in b}
    assert blocks == {
        "Deliver restic and resticprofile on CentOS 6/7": {"agents_install", "backup"},
        "Apply backup configuration on CentOS 6/7": {"agents_config", "backup"},
        "Enable backup schedule on CentOS 6/7": {"agents_install", "backup"},
    }
    init = next(b for b in el7._yaml(LEGACY) if b["name"] == "Enable backup schedule on CentOS 6/7")
    assert any(t["name"].startswith("[BAK-217]") for t in init["block"])


def test_legacy_task_ids_are_all_in_the_2xx_band_and_ungated_by_os_path():
    ids = el7._gated_ids(LEGACY)
    assert ids and all(i.startswith("BAK-2") and g is None for i, g in ids), ids


@pytest.mark.spec("BAK-204")
@pytest.mark.spec("BAK-205")
@pytest.mark.spec("BAK-208")
def test_secret_files_are_raw_secret_0600_and_profile_validation_matches_the_modern_command():
    for p in ("[BAK-204]", "[BAK-205]", "[BAK-208]"):
        v = _task(LEGACY, p)["vars"]
        assert v["_raw_secret"] is True and v["_raw_mode"] == "0600", p
    modern = _task(MAIN, "[BAK-024]")["ansible.builtin.template"]["validate"]
    legacy = _task(LEGACY, "[BAK-208]")["vars"]["_raw_validate"]
    assert legacy.replace("[host_agents_version_row]", "['default']").split() == modern.split()


@pytest.mark.spec("BAK-215")
@pytest.mark.spec("BAK-216")
@pytest.mark.spec("BAK-217")
def test_repo_probe_assertion_and_init_match_the_modern_logic_and_hide_secrets():
    modern = _task(MAIN, "[BAK-051]")["ansible.builtin.assert"]["that"]
    legacy = _task(LEGACY, "[BAK-216]")["ansible.builtin.assert"]["that"]
    assert " ".join(str(modern).split()) == " ".join(str(legacy).split())
    assert _task(LEGACY, "[BAK-215]")["no_log"] is True and _task(LEGACY, "[BAK-217]")["no_log"] is True
    assert "LC_ALL=C" in _task(LEGACY, "[BAK-215]")["ansible.builtin.raw"]


@pytest.mark.spec("BAK-218")
@pytest.mark.spec("BAK-219")
def test_sqlite_tasks_exist_for_the_raw_path_before_any_backup_file_and_only_act_when_the_input_is_set():
    names = [t.get("name", "") for t in _tasks(LEGACY)]
    assert names.index(next(n for n in names if n.startswith("[BAK-218]"))) < names.index(
        next(n for n in names if n.startswith("[BAK-203]"))
    )
    for p in ("[BAK-218]", "[BAK-219]"):
        assert "backup_sqlite_snapshots" in str(_task(LEGACY, p)["when"])


def test_legacy_uses_only_raw_or_controller_side_modules():
    for t in _tasks(LEGACY):
        for m in (k for k in t if k.startswith("ansible.builtin.")):
            assert m in {
                "ansible.builtin.raw",
                "ansible.builtin.assert",
                "ansible.builtin.set_fact",
                "ansible.builtin.include_role",
                "ansible.builtin.import_role",
            }, (t["name"], m)


# --------------------------------------------------------------------------
# Execution: legacy.yml under ansible-playbook (local connection, fake scp/systemctl)
# --------------------------------------------------------------------------


def _bak_vars(tmp_path, os_path="legacy_el7", restic="0.19.1", profile="0.33.1"):
    v = el7._env_vars(tmp_path)
    v.update(yaml.safe_load((BAK / "defaults" / "main.yml").read_text(encoding="utf-8")))
    t = str(tmp_path)
    v.update(
        {
            "host_agents_os_path": os_path,
            "host_agents_version_row": "legacy_el6" if os_path == "legacy_el6" else "default",
            "host_agents_is_legacy": True,
            "inventory_hostname": "host-a",
            "host_agents_inputs": {"backup_paths": ["/etc"], "backup_exclude_paths": [], "backup_pre_hooks": ["true"]},
            "host_agents_secrets": {
                "rustfs_access_key": "AKIA-secret",
                "rustfs_secret_key": "S3-secret",
                "restic_password": "pw-secret",
            },
            "backup_config_dir": t + "/etc/restic",
            "backup_env_path": t + "/etc/restic/env",
            "backup_password_path": t + "/etc/restic/password",
            "backup_profile_path": t + "/etc/restic/profiles.yaml",
            "backup_cache_dir": t + "/var/cache/restic",
            "backup_event_script_path": t + "/sbin/host-agents-backup-event",
            "backup_log_dir": t + "/var/log/host-agents",
            "backup_log_path": t + "/var/log/host-agents/backup.jsonl",
            "backup_state_dir": t + "/var/lib/host-agents",
            "backup_status_file": t + "/var/lib/host-agents/status.json",
            "backup_logrotate_path": t + "/etc/logrotate.d/host-agents-backup",
            "backup_cron_path": t + "/etc/cron.d/host-agents-backup",
            "backup_restic_binary": f"{t}/opt/restic/{restic}/restic",
            "backup_repository": t + "/repo",
            "backup_sources": ["/etc", "/opt/services"],
            "backup_excludes": v["backup_standard_excludes"] + ["/data/tmp"],
            "backup_schedule_hour": 2,
            "backup_schedule_minute": 7,
            "backup_run_command": t + "/bin/resticprofile backup",
            "rustfs_endpoint": "https://rustfs.example.com:9000",
            "rustfs_ca_file": "",
            "backup_init_enabled": False,
        }
    )
    v["host_agents_versions"][v["host_agents_version_row"]].update(restic=restic, resticprofile=profile)
    return v


def _seed_releases(tmp_path, extra, restic, profile):
    rbz = tmp_path / f"restic_{restic}_linux_amd64.bz2"
    rbz.write_bytes(bz2.compress(b"#!/bin/sh\necho restic-fixture\n"))
    rp = el7._release_tar(
        tmp_path,
        f"resticprofile_no_self_update_{profile}_linux_amd64.tar.gz",
        "resticprofile",
        b"#!/bin/sh\necho resticprofile-fixture\n",
    )
    extra["host_agents_checksums"] = dict(
        extra["host_agents_checksums"],
        restic={restic: {"amd64": hashlib.sha256(rbz.read_bytes()).hexdigest()}},
        resticprofile={profile: {"amd64": hashlib.sha256(rp.read_bytes()).hexdigest()}},
    )
    for agent, ver, f in (("restic", restic, rbz), ("resticprofile", profile, rp)):
        d = tmp_path / "cache" / agent / ver
        d.mkdir(parents=True, exist_ok=True)
        if not (d / f.name).exists():
            shutil.copy(f, d / f.name)
    (tmp_path / "bin").mkdir(exist_ok=True)


def _path_env(tmp_path):
    """Fake scp/systemctl on PATH, plus a python bunzip2 when the controller lacks bzip2 (restic ships as .bz2)."""
    env = el7._fakebin(tmp_path)
    if not shutil.which("bunzip2"):
        shim = tmp_path / "fakebin" / "bunzip2"
        shim.write_text(
            '#!/bin/sh\nexec python3 -c \'import bz2,sys; sys.stdout.buffer.write(bz2.decompress(open(sys.argv[2],"rb").read()))\' "$@"\n'
        )
        shim.chmod(0o755)
    return env


def _run_bak(tmp_path, os_path="legacy_el7", restic="0.19.1", profile="0.33.1", check=False, tags=None, **over):
    extra = _bak_vars(tmp_path, os_path, restic, profile)
    extra.update(over)
    _seed_releases(tmp_path, extra, restic, profile)
    tasks = [{"ansible.builtin.import_role": {"name": "ppzxc.provisioning.backup", "tasks_from": "legacy.yml"}}]
    handlers = [{"name": "Refresh backup tooling", "ansible.builtin.debug": {"msg": "refreshed"}}]
    return el7._play(tmp_path, tasks, extra, check=check, tags=tags, path_env=_path_env(tmp_path), handlers=handlers)


def _state(t):
    return {
        p: t / p
        for p in (
            "etc/restic/env",
            "etc/restic/password",
            "etc/restic/profiles.yaml",
            "sbin/host-agents-backup-event",
            "etc/cron.d/host-agents-backup",
            "etc/logrotate.d/host-agents-backup",
        )
    }


@pytest.mark.spec("BAK-203")
@pytest.mark.spec("BAK-204")
@pytest.mark.spec("BAK-205")
@pytest.mark.spec("BAK-206")
@pytest.mark.spec("BAK-207")
@pytest.mark.spec("BAK-208")
@pytest.mark.spec("BAK-209")
@pytest.mark.spec("BAK-210")
@pytest.mark.spec("BAK-211")
@pytest.mark.spec("BAK-212")
@pytest.mark.spec("BAK-213")
def test_el7_deploy_installs_tools_writes_config_matching_the_template_render_and_is_idempotent(tmp_path):
    res = _run_bak(tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    t = tmp_path
    assert (t / "bin" / "restic").readlink() == t / "opt" / "restic" / "0.19.1" / "restic"
    assert (t / "bin" / "resticprofile").readlink() == t / "opt" / "resticprofile" / "0.33.1" / "resticprofile"
    cron = (t / "etc" / "cron.d" / "host-agents-backup").read_text()
    assert cron.splitlines()[-1].startswith("7 2 * * * root set -a; . %s/etc/restic/env" % t)
    for p, mode in (
        ("etc/restic/env", "0o600"),
        ("etc/restic/password", "0o600"),
        ("etc/restic/profiles.yaml", "0o600"),
        ("sbin/host-agents-backup-event", "0o755"),
        ("etc/cron.d/host-agents-backup", "0o644"),
        ("etc/logrotate.d/host-agents-backup", "0o644"),
    ):
        assert oct((t / p).stat().st_mode & 0o777) == mode, p
    assert (t / "etc" / "restic" / "password").read_text() == "pw-secret"
    assert (t / "sbin" / "host-agents-backup-event").read_text() == (
        BAK / "files" / "host-agents-backup-event.sh"
    ).read_text()
    assert (t / "var" / "log" / "host-agents").is_dir() and (t / "var" / "lib" / "host-agents").is_dir()
    assert "AKIA-secret" not in res.stdout and "pw-secret" not in res.stdout and "S3-secret" not in res.stdout
    # Same bytes as the modern template module for the same variables.
    extra = _bak_vars(t)
    out = {n: t / f"via-{n}" for _, n in RAW_BAK}
    tasks = [{"ansible.builtin.template": {"src": str(TPL / n), "dest": str(out[n])}} for _, n in RAW_BAK]
    assert el7._play(t, tasks, extra).returncode == 0
    for dest, n in (
        ("etc/restic/env", "restic.env.j2"),
        ("etc/logrotate.d/host-agents-backup", "host-agents-backup.logrotate.j2"),
        ("etc/restic/profiles.yaml", "profiles.yaml.j2"),
        ("etc/cron.d/host-agents-backup", "host-agents-backup.cron.j2"),
    ):
        assert (t / dest).read_bytes() == out[n].read_bytes(), dest
    res2 = _run_bak(tmp_path)
    assert res2.returncode == 0, res2.stdout + res2.stderr
    assert "changed=0" in res2.stdout, res2.stdout


@pytest.mark.spec("BAK-209")
@pytest.mark.spec("BAK-210")
@pytest.mark.spec("BAK-211")
@pytest.mark.spec("BAK-212")
def test_el6_uses_the_legacy_el6_version_row_and_is_idempotent(tmp_path):
    res = _run_bak(tmp_path, "legacy_el6", "0.17.3", "0.29.1")
    assert res.returncode == 0, res.stdout + res.stderr
    t = tmp_path
    assert (t / "bin" / "restic").readlink() == t / "opt" / "restic" / "0.17.3" / "restic"
    assert (t / "bin" / "resticprofile").readlink() == t / "opt" / "resticprofile" / "0.29.1" / "resticprofile"
    prof = yaml.safe_load((t / "etc" / "restic" / "profiles.yaml").read_text())
    assert prof["global"]["restic-binary"].endswith("/restic/0.17.3/restic")
    res2 = _run_bak(tmp_path, "legacy_el6", "0.17.3", "0.29.1")
    assert res2.returncode == 0 and "changed=0" in res2.stdout, res2.stdout


@pytest.mark.spec("BAK-201")
@pytest.mark.spec("BAK-202")
def test_shared_derivation_uses_the_raw_probe_and_the_el6_row_and_cron_on_legacy_hosts(tmp_path):
    out = tmp_path / "derived.json"
    names = ("[BAK-201]", "[BAK-202]", "[BAK-012]", "[BAK-013]")
    tasks = [t for t in _tasks(MAIN) if t.get("name", "").startswith(names)]
    tasks.append(
        {
            "ansible.builtin.copy": {
                "dest": str(out),
                "content": "{{ {'bin': backup_restic_binary, 'cron': backup_use_cron | bool, "
                "'cond': _backup_conditional.results | selectattr('stat.exists') | map(attribute='item') | list} | to_json }}",
            }
        }
    )
    extra = _bak_vars(tmp_path, "legacy_el6", "0.17.3", "0.29.1")
    for k in ("backup_restic_binary", "backup_sources", "backup_excludes", "backup_repository"):
        extra.pop(k)
    extra.update(
        backup_conditional_paths=[str(tmp_path), str(tmp_path / "absent")], host_agents_install_root="/opt/host-agents"
    )
    res = el7._play(tmp_path, tasks, extra)
    assert res.returncode == 0, res.stdout + res.stderr
    assert json.loads(out.read_text()) == {
        "bin": "/opt/host-agents/restic/0.17.3/restic",
        "cron": True,
        "cond": [str(tmp_path)],
    }


@pytest.mark.spec("BAK-203")
def test_check_mode_changes_nothing_and_a_converged_host_reports_no_change(tmp_path):
    res = _run_bak(tmp_path, check=True)
    assert res.returncode == 0, res.stdout + res.stderr
    t = tmp_path
    assert not any(p.exists() for p in _state(t).values())
    assert not (t / "bin" / "restic").exists() and not (t / "scp.log").exists()
    assert not (t / "var" / "cache" / "restic").exists()
    assert "AKIA-secret" not in res.stdout and "pw-secret" not in res.stdout
    assert _run_bak(tmp_path).returncode == 0
    res3 = _run_bak(tmp_path, check=True)
    assert res3.returncode == 0 and "changed=0" in res3.stdout, res3.stdout


@pytest.mark.spec("BAK-203")
def test_config_tag_run_has_no_install_phase_and_install_tag_run_has_no_config_phase(tmp_path):
    res = _run_bak(tmp_path, tags="agents_install")
    assert res.returncode == 0, res.stdout + res.stderr
    t = tmp_path
    assert (t / "bin" / "restic").is_symlink() and (t / "etc" / "cron.d" / "host-agents-backup").exists()
    assert not (t / "etc" / "restic" / "env").exists()
    res2 = _run_bak(tmp_path, tags="agents_config")
    assert "BAK-203" in res2.stdout and "BAK-209" not in res2.stdout and "BAK-213" not in res2.stdout
    assert (t / "etc" / "restic" / "env").exists()


@pytest.mark.spec("BAK-218")
@pytest.mark.spec("BAK-219")
def test_a_missing_sqlite3_stops_the_raw_path_before_any_backup_file_is_written(tmp_path):
    inputs = {
        "backup_paths": ["/etc"],
        "backup_exclude_paths": [],
        "backup_pre_hooks": [],
        "backup_sqlite_snapshots": ["/srv/app/data.db"],
    }
    extra = _bak_vars(tmp_path)
    extra.update(
        host_agents_inputs=inputs,
        backup_sqlite_snapshot_script_path=str(tmp_path / "sbin" / "snap"),
        backup_sqlite_snapshot_dir=str(tmp_path / "snaps"),
    )
    _seed_releases(tmp_path, extra, "0.19.1", "0.33.1")
    tasks = [{"ansible.builtin.import_role": {"name": "ppzxc.provisioning.backup", "tasks_from": "legacy.yml"}}]
    if shutil.which("sqlite3"):
        pytest.skip("sqlite3 is installed on this machine")
    res = el7._play(tmp_path, tasks, extra, path_env=el7._fakebin(tmp_path))
    assert res.returncode != 0 and "sqlite3" in res.stdout + res.stderr
    assert not (tmp_path / "etc" / "restic" / "env").exists()
