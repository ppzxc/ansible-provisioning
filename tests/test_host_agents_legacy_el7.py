"""Host Agents on CentOS 7 (legacy_el7, ADR-0006 §2.9, Spec #38 / Ticket-9).

There is no CentOS 7 image, so (ADR-0006 Seam 3) the legacy path is covered by:
* structure tests (OS-path gates, tags, SPEC-IDs),
* byte-identical rendering of the modern ``template`` result vs the legacy ``lookup('template')`` content,
* the real ``legacy.yml`` task files (shared with CentOS 6) executed with ``ansible-playbook`` on a local connection, with a fake
  ``scp``/``systemctl`` on PATH and every host path redirected into a temp dir,
* the documented canary runbook on the first real CentOS 7 host.
"""

import hashlib
import shutil
from pathlib import Path

import pytest
import yaml
from _helpers import AGENT, MON, RAWP, fake_otel_release, load_tasks, load_yaml, release_tar, task_named
from _legacy_harness import env_vars, fakebin, gated_ids, play

# --------------------------------------------------------------------------
# Structure: OS-path gates, tags, IDs
# --------------------------------------------------------------------------


def test_no_legacy_path_is_skipped_by_the_probe_anymore():
    # legacy_el6 landed in #48: the probe no longer ends the role for any OS path.
    probe = load_yaml(MON / "tasks" / "probe.yml")
    assert not [t for t in probe if "ansible.builtin.meta" in t]
    assert not [t for t in probe if t.get("name", "").startswith(("[MON-028]",))]


def test_modern_blocks_are_gated_and_legacy_file_is_imported_behind_the_gate():
    main = load_yaml(MON / "tasks" / "main.yml")
    for block in (b for b in main if "block" in b and b.get("name", "").split()[0] != "Emit"):
        cond = block.get("when")
        conds = cond if isinstance(cond, list) else [cond]
        modern = "host_agents_os_path == 'modern'" in conds
        nested_modern = any(t.get("when") == "host_agents_os_path == 'modern'" for t in block["block"] if "block" in t)
        assert modern or nested_modern, block["name"]
    imp = next(t for t in main if t.get("ansible.builtin.import_tasks") == "legacy.yml")
    assert imp["when"] == "host_agents_is_legacy | bool"
    consts = load_yaml(AGENT / "vars" / "main.yml")
    assert (
        consts["host_agents_is_legacy"]
        == "{{ (host_agents_os_path | default('modern')) in ['legacy_el6', 'legacy_el7'] }}"
    )


# --------------------------------------------------------------------------
# Rendering: the legacy content is the modern template output, byte for byte
# --------------------------------------------------------------------------


RENDERED = [  # (role, template)
    (MON, "otelcol-contrib.yaml.j2"),
    (MON, "secrets.env.j2"),
    (MON, "otelcol-contrib.service.j2"),
]


@pytest.mark.parametrize("role,name", RENDERED, ids=[n for _, n in RENDERED])
def test_lookup_render_is_byte_identical_to_the_template_module(tmp_path, role, name):
    extra = env_vars(tmp_path)
    extra["otelcol_run_as_root"] = False  # one source, compared against itself (modern flavor)
    tasks = [
        {"ansible.builtin.template": {"src": str(role / "templates" / name), "dest": str(tmp_path / "via-template")}},
        {
            "ansible.builtin.copy": {
                "content": "{{ lookup('ansible.builtin.template', '%s') }}" % (role / "templates" / name),
                "dest": str(tmp_path / "via-lookup"),
            }
        },
    ]
    res = play(tmp_path, tasks, extra)
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "via-lookup").read_bytes() == (tmp_path / "via-template").read_bytes()


def test_unit_runs_as_root_with_the_remaining_hardening_on_legacy_only(tmp_path):
    def unit(root):
        extra = env_vars(tmp_path)
        extra["otelcol_run_as_root"] = root
        res = play(
            tmp_path,
            [
                {
                    "ansible.builtin.template": {
                        "src": str(MON / "templates" / "otelcol-contrib.service.j2"),
                        "dest": str(tmp_path / "u"),
                    }
                }
            ],
            extra,
        )
        assert res.returncode == 0, res.stdout + res.stderr
        return (tmp_path / "u").read_text()

    legacy, modern = unit(True), unit(False)
    for line in (
        "User=root",
        "Group=root",
        "NoNewPrivileges=true",
        "ProtectSystem=full",
        "ProtectHome=true",
        "PrivateTmp=true",
        "EnvironmentFile=",
    ):
        assert line in legacy
    assert "CAP_DAC_READ_SEARCH" not in legacy and "AmbientCapabilities" not in legacy
    assert "User=otelcol" in modern and "AmbientCapabilities=CAP_DAC_READ_SEARCH" in modern
    assert "User=root" not in modern
    assert (
        load_yaml(MON / "defaults" / "main.yml")["otelcol_run_as_root"]
        == "{{ host_agents_is_legacy | default(false) | bool }}"
    )


# --------------------------------------------------------------------------
# Execution: the real legacy task files under ansible-playbook (local connection)
# --------------------------------------------------------------------------


def _mon_extra(tmp_path):
    extra = env_vars(tmp_path)
    extra["otelcol_alive_grace_seconds"] = 0
    tgz, sha, _ = fake_otel_release(tmp_path)
    extra["host_agents_versions"] = {"default": dict(extra["host_agents_versions"]["default"], otelcol_contrib="9.9.9")}
    extra["host_agents_checksums"] = dict(extra["host_agents_checksums"], otelcol_contrib={"9.9.9": {"amd64": sha}})
    # deliver URL is file://: patch via the cache seed instead of the network (fetch_binary downloads with get_url).
    return extra, tgz


def _run_mon(tmp_path, check=False, tags=None):
    extra, tgz = _mon_extra(tmp_path)
    cache = tmp_path / "cache" / "otelcol-contrib" / "9.9.9"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / tgz.name
    if not target.exists():
        shutil.copy(tgz, target)
    (tmp_path / "bin").mkdir(exist_ok=True)
    tasks = [{"ansible.builtin.import_role": {"name": "ppzxc.provisioning.monitoring", "tasks_from": "legacy.yml"}}]
    return play(tmp_path, tasks, extra, check=check, tags=tags, path_env=fakebin(tmp_path))


def _mon_state(tmp_path):
    t = tmp_path
    return {
        "bin": t / "bin" / "otelcol-contrib",
        "cfg": t / "etc" / "otelcol" / "config.yaml",
        "env": t / "etc" / "otelcol-contrib" / "secrets.env",
        "unit": t / "etc" / "systemd" / "otelcol-contrib.service",
    }


@pytest.mark.spec("MON-100")
@pytest.mark.spec("MON-104")
@pytest.mark.spec("MON-105")
@pytest.mark.spec("MON-106")
@pytest.mark.spec("MON-200")
@pytest.mark.spec("MON-201")
@pytest.mark.spec("MON-202")
@pytest.mark.spec("MON-203")
@pytest.mark.spec("MON-204")
@pytest.mark.spec("MON-207")
@pytest.mark.spec("MON-210")
@pytest.mark.spec("MON-212")
@pytest.mark.spec("MON-214")
@pytest.mark.spec("MON-215")
@pytest.mark.spec("MON-216")
def test_otelcol_legacy_deploy_installs_validates_switches_and_enables_then_is_idempotent(tmp_path):
    res = _run_mon(tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    s = _mon_state(tmp_path)
    opt = tmp_path / "opt" / "otelcol-contrib" / "9.9.9"
    assert s["bin"].is_symlink() and s["bin"].readlink() == opt / "otelcol-contrib"
    assert (opt / "otelcol-contrib").read_bytes() == fake_otel_release(tmp_path)[2]
    assert oct(s["env"].stat().st_mode & 0o777) == "0o600" and oct(s["cfg"].stat().st_mode & 0o777) == "0o640"
    assert "User=root" in s["unit"].read_text()
    assert "s3cr3t-token" not in res.stdout + res.stderr
    assert "o2.example:5080/api/default" in s["cfg"].read_text()
    log = (tmp_path / "systemctl.log").read_text().splitlines()
    assert "daemon-reload" in log and "enable otelcol-contrib" in log and "start otelcol-contrib" in log
    assert "restart otelcol-contrib" in log  # first install restarts through the handler
    assert "-P 2222" in (tmp_path / "scp.log").read_text()
    # Second run: nothing changes, nothing restarts, nothing is uploaded again.
    (tmp_path / "systemctl.log").unlink()
    (tmp_path / "scp.log").unlink()
    res2 = _run_mon(tmp_path)
    assert res2.returncode == 0, res2.stdout + res2.stderr
    assert "changed=0" in res2.stdout, res2.stdout
    assert not (tmp_path / "scp.log").exists()
    assert not (tmp_path / "systemctl.log").exists() or "restart" not in (tmp_path / "systemctl.log").read_text()


@pytest.mark.spec("MON-211")
def test_smoke_failure_fails_the_host_and_keeps_the_old_symlink(tmp_path):
    res = _run_mon(tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    s = _mon_state(tmp_path)
    old_target = s["bin"].readlink()
    # A new "release" whose binary cannot run (e.g. glibc/kernel too old) must not switch the symlink.
    extra, _ = _mon_extra(tmp_path)
    body = b"#!/bin/sh\nexit 127\n"
    tgz = release_tar(tmp_path, "otelcol-contrib_9.9.10_linux_amd64.tar.gz", "otelcol-contrib", body)
    cache = tmp_path / "cache" / "otelcol-contrib" / "9.9.10"
    cache.mkdir(parents=True)
    shutil.copy(tgz, cache / tgz.name)
    extra["host_agents_versions"] = {
        "default": dict(extra["host_agents_versions"]["default"], otelcol_contrib="9.9.10")
    }
    extra["host_agents_checksums"] = {
        "otelcol_contrib": {"9.9.10": {"amd64": hashlib.sha256(tgz.read_bytes()).hexdigest()}}
    }
    res = play(
        tmp_path,
        [{"ansible.builtin.import_role": {"name": "ppzxc.provisioning.monitoring", "tasks_from": "legacy.yml"}}],
        extra,
        path_env=fakebin(tmp_path),
    )
    assert res.returncode != 0 and "MON-211" in res.stdout
    assert s["bin"].readlink() == old_target  # fallback: previous version stays in service


def test_config_tag_run_reapplies_config_without_reinstalling(tmp_path):
    assert _run_mon(tmp_path).returncode == 0
    s = _mon_state(tmp_path)
    s["cfg"].write_text("stale: true\n")
    s["env"].unlink()
    (tmp_path / "scp.log").unlink()
    (tmp_path / "systemctl.log").unlink()
    res = _run_mon(tmp_path, tags="agents_config")
    assert res.returncode == 0, res.stdout + res.stderr
    # The tag filter must reach the include/import'ed raw tasks, not only the blocks.
    assert "o2.example:5080/api/default" in s["cfg"].read_text() and s["env"].exists()
    assert not (tmp_path / "scp.log").exists()  # no binary upload on a Config run
    log = (tmp_path / "systemctl.log").read_text().splitlines()
    assert "restart otelcol-contrib" in log and "daemon-reload" not in log


def test_install_tag_run_installs_binary_and_unit_without_touching_config(tmp_path):
    _run_mon(tmp_path, tags="agents_install")
    s = _mon_state(tmp_path)
    # Binary delivery and the unit run; nothing from the config phase is written.
    assert (tmp_path / "opt" / "otelcol-contrib" / "9.9.9" / "otelcol-contrib").exists() and s["unit"].exists()
    assert not s["cfg"].exists() and not s["env"].exists()


@pytest.mark.spec("MON-101")
@pytest.mark.spec("MON-102")
@pytest.mark.spec("MON-103")
def test_check_mode_probes_and_prints_diff_without_secrets_or_changes(tmp_path):
    first = _run_mon(tmp_path)
    assert first.returncode == 0, first.stdout + first.stderr
    s = _mon_state(tmp_path)
    s["cfg"].write_text("stale: true\n")
    s["env"].write_text("O2_BASIC_AUTH=old-secret-value\n")
    res = _run_mon(tmp_path, check=True, tags="agents_config")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "-stale: true" in res.stdout and "remote:" in res.stdout
    assert "old-secret-value" not in res.stdout and "s3cr3t-token" not in res.stdout
    assert "secret content hidden" in res.stdout
    assert s["cfg"].read_text() == "stale: true\n" and s["env"].read_text() == "O2_BASIC_AUTH=old-secret-value\n"


@pytest.mark.spec("MON-104")
@pytest.mark.spec("MON-109")
def test_binary_upload_wires_password_auth_through_sshpass_env_without_leaking_it():
    raw = (RAWP / "tasks" / "upload.yml").read_text(encoding="utf-8")
    tasks = yaml.safe_load(raw)
    scp = next(t for blk in tasks if "block" in blk for t in blk["block"] if t.get("name", "").startswith("[MON-104]"))
    assert "SSHPASS" in str(scp["environment"]) and "ansible_password" in str(scp["environment"])
    assert "ansible_password" not in str(scp["ansible.builtin.command"]["argv"])
    check = next(
        t for blk in tasks if "block" in blk for t in blk["block"] if t.get("name", "").startswith("[MON-109]")
    )
    assert "sshpass" in str(check) and check["delegate_to"] == "localhost" and check["check_mode"] is False


# --------------------------------------------------------------------------
# Structure of the shared raw files (monitoring legacy.yml + agent_binary raw_* + raw_provisioning upload)
# --------------------------------------------------------------------------

RAW_FILES = (
    MON / "tasks" / "legacy.yml",
    AGENT / "tasks" / "raw_deliver.yml",
    AGENT / "tasks" / "raw_switch.yml",
    RAWP / "tasks" / "upload.yml",
)


def test_legacy_task_files_use_only_raw_or_controller_side_modules():
    allowed_controller = {
        "ansible.builtin.assert",
        "ansible.builtin.set_fact",
        "ansible.builtin.import_role",
        "ansible.builtin.include_role",
        "ansible.builtin.include_tasks",
        "ansible.builtin.meta",
        "ansible.builtin.debug",
        "ansible.builtin.get_url",
        "ansible.builtin.unarchive",
        "ansible.builtin.shell",
        "ansible.builtin.stat",
        "ansible.builtin.file",
        "ansible.builtin.command",
    }
    for path in RAW_FILES:
        for t in load_tasks(path):
            mods = [k for k in t if k.startswith("ansible.builtin.")]
            for m in mods:
                assert m == "ansible.builtin.raw" or m in allowed_controller, (path.name, t.get("name"), m)
            # Anything that is not raw must not touch the target: only controller-side tasks may remain.
            if mods and mods[0] in {
                "ansible.builtin.stat",
                "ansible.builtin.file",
                "ansible.builtin.shell",
                "ansible.builtin.command",
                "ansible.builtin.get_url",
                "ansible.builtin.unarchive",
            }:
                assert t.get("delegate_to") == "localhost" or "[MON-04" in t.get("name", ""), (path.name, t.get("name"))


def test_legacy_blocks_keep_the_modern_tag_split():
    blocks = {b["name"]: set(b["tags"]) for b in load_yaml(MON / "tasks" / "legacy.yml") if "block" in b}
    assert blocks == {
        "Install otelcol on CentOS 6/7": {"agents_install", "otel"},
        "Apply otelcol configuration on CentOS 6/7": {"agents_config", "otel"},
        "Enable otelcol service on CentOS 6/7": {"agents_install", "otel"},
    }


@pytest.mark.spec("MON-208")
@pytest.mark.spec("MON-209")
def test_every_binary_include_passes_tags_with_apply_and_calls_the_shared_role():
    for t in load_tasks(MON / "tasks" / "legacy.yml"):
        inc = t.get("ansible.builtin.include_role")
        if inc:
            assert inc["name"] == "ppzxc.provisioning.agent_binary" and inc["apply"]["tags"], t["name"]
            assert inc["tasks_from"] in ("raw_deliver", "raw_switch")


@pytest.mark.spec("MON-206")
@pytest.mark.spec("MON-213")
def test_secret_files_are_raw_secret_and_unit_is_notifying():
    v = task_named(MON / "tasks" / "legacy.yml", "[MON-206]")["vars"]
    assert v["_raw_secret"] is True and v["_raw_mode"] == "0600"
    unit = task_named(MON / "tasks" / "legacy.yml", "[MON-213]")["vars"]
    assert unit["_raw_handler"] == ["Reload systemd daemon (raw)", "Restart otelcol-contrib (raw)"]
    names = [t["name"] for t in load_tasks(MON / "tasks" / "legacy.yml") if "name" in t]
    assert names.index(next(n for n in names if n.startswith("[MON-209]"))) < names.index(
        next(n for n in names if n.startswith("[MON-213]"))
    )  # symlink before unit
    assert names.index(next(n for n in names if n.startswith("[MON-207]"))) < names.index(
        next(n for n in names if n.startswith("[MON-209]"))
    )  # validate before symlink
    handlers = [h["name"] for h in load_yaml(MON / "handlers" / "main.yml")]
    assert "Reload systemd daemon (raw)" in handlers and "Restart otelcol-contrib (raw)" in handlers


def test_spec_id_bands_follow_the_os_gate_of_each_legacy_task():
    # 1xx = CentOS 6 only, 2xx = CentOS 7 only or shared by both legacy paths (ADR-0006 §3).
    mon = gated_ids(MON / "tasks" / "legacy.yml")
    assert mon
    for spec_id, gate in mon:
        band = int(spec_id.split("-")[1]) // 100
        assert band in (1, 2), spec_id
        assert (gate == "legacy_el6") == (band == 1), (spec_id, gate)
        assert gate in (None, "legacy_el6", "legacy_el7"), (spec_id, gate)
    assert {i for i, g in mon if g == "legacy_el6"} == {"MON-110", "MON-114", "MON-119", "MON-121", "MON-122"}
    assert {i for i, g in mon if g == "legacy_el7"} == {"MON-201", "MON-202", "MON-213", "MON-215"}
    # Shared raw helpers keep their bands: MON-100~109 (upload) and MON-210~212 (install dir/smoke/switch).
    for path in RAW_FILES[1:]:
        for spec_id, gate in gated_ids(path):
            assert gate is None and (100 <= int(spec_id[4:]) <= 109 or 210 <= int(spec_id[4:]) <= 212), spec_id


def test_the_shared_raw_helpers_do_not_live_in_the_monitoring_role():
    # backup and the Service Address Pin reach them through the collection roles, not through monitoring files.
    for name in ("raw_upload.yml", "legacy_deliver_binary.yml", "legacy_switch_binary.yml"):
        assert not (MON / "tasks" / name).exists()


def _extra_for_run(tmp_path):
    extra, _tgz = _mon_extra(tmp_path)
    cache = tmp_path / "cache" / "otelcol-contrib" / "9.9.9"
    cache.mkdir(parents=True, exist_ok=True)
    if not (cache / _tgz.name).exists():
        shutil.copy(_tgz, cache / _tgz.name)
    (tmp_path / "bin").mkdir(exist_ok=True)
    return extra


def _run_with(tmp_path, extra, check=False, fake=None):
    env = fakebin(tmp_path)
    for name, body in (fake or {}).items():
        (tmp_path / "fakebin" / name).write_text(body)
        (tmp_path / "fakebin" / name).chmod(0o755)
    tasks = [{"ansible.builtin.import_role": {"name": "ppzxc.provisioning.monitoring", "tasks_from": "legacy.yml"}}]
    return play(tmp_path, tasks, extra, check=check, path_env=env)


@pytest.mark.spec("MON-107")
def test_check_mode_changes_nothing_on_a_fresh_host_and_a_converged_host_reports_no_upload(tmp_path):
    extra = _extra_for_run(tmp_path)
    fresh = _run_with(tmp_path, extra, check=True)
    assert fresh.returncode == 0, fresh.stdout + fresh.stderr
    s = _mon_state(tmp_path)
    assert not any(p.exists() or p.is_symlink() for p in s.values())  # nothing was written
    assert not (tmp_path / "opt").exists() and not (tmp_path / "scp.log").exists()
    assert "would upload via scp and install" in fresh.stdout
    assert "restart" not in (tmp_path / "systemctl.log").read_text() if (tmp_path / "systemctl.log").exists() else True
    assert _run_with(tmp_path, extra).returncode == 0
    (tmp_path / "scp.log").unlink()
    again = _run_with(tmp_path, extra, check=True)
    assert again.returncode == 0, again.stdout + again.stderr
    assert "would stay unchanged" in again.stdout and "changed=0" in again.stdout, again.stdout
    assert not (tmp_path / "scp.log").exists()


@pytest.mark.spec("MON-108")
def test_a_corrupted_upload_fails_the_host_removes_the_staged_file_and_keeps_the_target(tmp_path):
    corrupt_scp = (
        '#!/bin/sh\nfor a; do last="$a"; done\nsrc=""; for a; do prev="$src"; src="$a"; done\n'
        'cp "$prev" "${last#*:}"; echo corrupt >> "${last#*:}"\n'
    )
    res = _run_with(tmp_path, _extra_for_run(tmp_path), fake={"scp": corrupt_scp})
    assert res.returncode != 0 and "MON-105" in res.stdout and "MON-108" in res.stdout
    assert not (tmp_path / "opt" / "otelcol-contrib" / "9.9.9" / "otelcol-contrib").exists()
    assert not list(Path("/var/tmp").glob("otelcol-contrib.*.raw.upload"))  # staging is cleaned up


@pytest.mark.spec("MON-109")
def test_a_keyless_upload_without_sshpass_fails_before_anything_is_uploaded(tmp_path):
    extra = _extra_for_run(tmp_path)
    extra["ansible_ssh_private_key_file"] = ""
    res = _run_with(tmp_path, extra, fake={"sshpass": "#!/bin/sh\nexit 1\n"})
    assert res.returncode != 0 and "MON-109" in res.stdout
    assert not (tmp_path / "scp.log").exists()


@pytest.mark.spec("MON-216")
def test_a_collector_that_never_comes_up_fails_only_that_host_with_the_journal_tail(tmp_path):
    never_active = (
        '#!/bin/sh\necho "$@" >> %s/systemctl.log\n'
        'case "$1" in is-active) exit 3;; is-enabled) exit 1;; esac\nexit 0\n' % tmp_path
    )
    res = _run_with(
        tmp_path,
        _extra_for_run(tmp_path),
        fake={"systemctl": never_active, "journalctl": "#!/bin/sh\necho JOURNAL-TAIL\n"},
    )
    assert res.returncode != 0 and "still not active after retry" in res.stdout and "JOURNAL-TAIL" in res.stdout
