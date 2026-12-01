"""Host Agents on CentOS 7 (legacy_el7, ADR-0006 §2.9, Spec #38 / Ticket-9).

There is no CentOS 7 image, so (ADR-0006 Seam 3) the legacy path is covered by:
* structure tests (OS-path gates, tags, SPEC-IDs),
* byte-identical rendering of the modern ``template`` result vs the legacy ``lookup('template')`` content,
* the real ``legacy.yml`` task files (shared with CentOS 6) executed with ``ansible-playbook`` on a local connection, with a fake
  ``scp``/``systemctl`` on PATH and every host path redirected into a temp dir,
* the documented canary runbook on the first real CentOS 7 host.
"""

import getpass
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_probe import (
    resource_attributes as host_agents_resource_attributes,
)

PROVISIONING = ROOT_DIR / "collections" / "ansible_collections" / "ppzxc" / "provisioning"
MON = PROVISIONING / "roles" / "monitoring"
AGENT = PROVISIONING / "roles" / "agent_binary"
RAWP = PROVISIONING / "roles" / "raw_provisioning"


def _yaml(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _flat(items):
    for t in items:
        yield t
        yield from _flat(t.get("block", []))


def _tasks(path):
    return list(_flat(_yaml(path)))


def _task(path, prefix):
    return next(t for t in _tasks(path) if t.get("name", "").startswith(prefix))


# --------------------------------------------------------------------------
# Structure: OS-path gates, tags, IDs
# --------------------------------------------------------------------------


def test_no_legacy_path_is_skipped_by_the_probe_anymore():
    # legacy_el6 landed in #48: the probe no longer ends the role for any OS path.
    probe = _yaml(MON / "tasks" / "probe.yml")
    assert not [t for t in probe if "ansible.builtin.meta" in t]
    assert not [t for t in probe if t.get("name", "").startswith(("[MON-028]",))]


def test_modern_blocks_are_gated_and_legacy_file_is_imported_behind_the_gate():
    main = _yaml(MON / "tasks" / "main.yml")
    for block in (b for b in main if "block" in b and b.get("name", "").split()[0] != "Emit"):
        cond = block.get("when")
        conds = cond if isinstance(cond, list) else [cond]
        modern = "host_agents_os_path == 'modern'" in conds
        nested_modern = any(t.get("when") == "host_agents_os_path == 'modern'" for t in block["block"] if "block" in t)
        assert modern or nested_modern, block["name"]
    imp = next(t for t in main if t.get("ansible.builtin.import_tasks") == "legacy.yml")
    assert imp["when"] == "host_agents_is_legacy | bool"
    consts = _yaml(AGENT / "vars" / "main.yml")
    assert (
        consts["host_agents_is_legacy"]
        == "{{ (host_agents_os_path | default('modern')) in ['legacy_el6', 'legacy_el7'] }}"
    )


def _gated_ids(path):
    """(SPEC-ID, effective OS gate) for every task in a legacy file; the gate is the task's own os_path condition."""
    out = []
    for t in _tasks(path):
        if not t.get("name", "").startswith("[") or "block" in t:
            continue
        conds = t.get("when", [])
        conds = conds if isinstance(conds, list) else [conds]
        gate = next((c.split("== ")[1].strip("'") for c in conds if str(c).startswith("host_agents_os_path == ")), None)
        out.append((t["name"].split("]")[0].lstrip("["), gate))
    return out


# --------------------------------------------------------------------------
# Rendering: the legacy content is the modern template output, byte for byte
# --------------------------------------------------------------------------


def _id(flag):
    return subprocess.run(["id", flag], capture_output=True, text=True).stdout.strip()


def _env_vars(tmp_path):
    """Role defaults + constants, redirected into tmp_path, as extra-vars (highest precedence)."""
    v = {}
    for f in (
        AGENT / "defaults" / "main.yml",
        MON / "defaults" / "main.yml",
        AGENT / "vars" / "main.yml",
        MON / "vars" / "main.yml",
    ):
        v.update(_yaml(f))
    t = str(tmp_path)
    for d in ("etc/systemd", "etc/cron.d", "etc/logrotate.d", "sbin"):  # exist on a real host
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    v.update(
        {
            "host_agents_os_path": "legacy_el7",
            "host_agents_os_arch": "amd64",
            "host_agents_os_type": "linux",
            "host_agents_os_description": "CentOS Linux 7 (Core)",
            "host_agents_os_family": "RedHat",
            "host_agents_os_major_version": "7",
            "host_agents_owner": _id("-un"),
            "host_agents_group": _id("-gn"),
            "host_agents_cache_dir": t + "/cache",
            "host_agents_install_root": t + "/opt",
            "host_agents_bin_dir": t + "/bin",
            "otelcol_storage_dir": t + "/var/otelcol",
            "otelcol_config_dir": t + "/etc/otelcol",
            "otelcol_config_path": t + "/etc/otelcol/config.yaml",
            "otelcol_secrets_dir": t + "/etc/otelcol-contrib",
            "otelcol_secrets_path": t + "/etc/otelcol-contrib/secrets.env",
            "otelcol_systemd_unit_dir": t + "/etc/systemd",
            "o2_endpoint": "https://o2.example:5080",
            "o2_org": "default",
            "host_agents_inputs": {
                "otel_logs": [
                    {"path": "/var/log/messages", "stream": "system_logs"},
                    {"path": "/var/log/secure", "stream": "security_logs"},
                ],
                "otel_docker_metrics": False,
            },
            "host_agents_secrets": {
                "ingest_token": "s3cr3t-token",
                "rustfs_access_key": "AKIA-secret",
                "rustfs_secret_key": "S3-secret",
            },
            "host_agents_journald": False,
            "host_agents_resource_attrs": host_agents_resource_attributes(
                "h1",
                "production",
                {
                    "arch": "amd64",
                    "type": "linux",
                    "os_id": "centos",
                    "version": "7.9.2009",
                    "description": "CentOS Linux 7 (Core)",
                    "machine_id": "",
                },
                "192.0.2.7",
            ),
        }
    )
    return v


def _play(tmp_path, tasks, extra, check=False, tags=None, path_env=None, handlers=None):

    vars_file = tmp_path / "vars.json"
    vars_file.write_text(json.dumps(extra))
    pb = tmp_path / "pb.yml"
    pb.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "gather_facts": False,
                    "connection": "local",
                    "become": False,
                    "vars": {
                        "ansible_user": getpass.getuser(),
                        "ansible_host": "127.0.0.1",
                        "ansible_port": 2222,
                        "ansible_ssh_private_key_file": "/tmp/secret-key-path",
                    },
                    "tasks": tasks,
                    "handlers": handlers or [],
                }
            ]
        )
    )
    env = dict(os.environ, ANSIBLE_NOCOLOR="1", **(path_env or {}))
    cmd = ["ansible-playbook", "-i", "localhost,", str(pb), "-e", "@" + str(vars_file)]
    if check:
        cmd += ["--check", "--diff"]
    if tags:
        cmd += ["--tags", tags]
    return subprocess.run(
        cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=ROOT_DIR, timeout=300, env=env
    )


RENDERED = [  # (role, template)
    (MON, "otelcol-contrib.yaml.j2"),
    (MON, "secrets.env.j2"),
    (MON, "otelcol-contrib.service.j2"),
]


@pytest.mark.parametrize("role,name", RENDERED, ids=[n for _, n in RENDERED])
def test_lookup_render_is_byte_identical_to_the_template_module(tmp_path, role, name):
    extra = _env_vars(tmp_path)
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
    res = _play(tmp_path, tasks, extra)
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "via-lookup").read_bytes() == (tmp_path / "via-template").read_bytes()


def test_unit_runs_as_root_with_the_remaining_hardening_on_legacy_only(tmp_path):
    def unit(root):
        extra = _env_vars(tmp_path)
        extra["otelcol_run_as_root"] = root
        res = _play(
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
        _yaml(MON / "defaults" / "main.yml")["otelcol_run_as_root"]
        == "{{ host_agents_is_legacy | default(false) | bool }}"
    )


# --------------------------------------------------------------------------
# Execution: the real legacy task files under ansible-playbook (local connection)
# --------------------------------------------------------------------------


def _fakebin(tmp_path):
    """Fake scp (copy) and systemctl (stateful, logged) on PATH."""
    b = tmp_path / "fakebin"
    b.mkdir(exist_ok=True)
    (b / "scp").write_text(
        '#!/bin/sh\necho "$@" >> %s/scp.log\nfor a; do last="$a"; done\n'
        'src=""; for a; do prev="$src"; src="$a"; done\ncp "$prev" "${last#*:}"\n' % tmp_path
    )
    (b / "systemctl").write_text(
        '#!/bin/sh\necho "$@" >> %(t)s/systemctl.log\nst=%(t)s/systemctl.state; touch "$st"\n'
        'case "$1" in\n is-enabled) grep -q "^enabled $2$" "$st";;\n is-active) grep -q "^active $2$" "$st";;\n'
        ' enable) echo "enabled $2" >> "$st";;\n start) echo "active $2" >> "$st";;\n *) true;;\nesac\n'
        % {"t": tmp_path}
    )
    for f in ("scp", "systemctl"):
        (b / f).chmod(0o755)
    return {"PATH": "%s:%s" % (b, os.environ["PATH"])}


def _release_tar(tmp_path, name, member, body):
    """Deterministic tarball (fixed gzip/tar mtimes) so repeated runs see the same SHA256."""
    import gzip

    tgz = tmp_path / name
    if not tgz.exists():
        info = tarfile.TarInfo(member)
        info.size, info.mode, info.mtime = len(body), 0o755, 0
        with (
            open(tgz, "wb") as raw,
            gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz,
            tarfile.open(fileobj=gz, mode="w") as t,
        ):
            t.addfile(info, io.BytesIO(body))
    return tgz


def _fake_otel_release(tmp_path):
    body = b'#!/bin/sh\n[ "$1" = validate ] && exit 0\n[ "$1" = --version ] && echo otelcol-contrib 9.9.9 && exit 0\nexit 3\n'
    tgz = _release_tar(tmp_path, "otelcol-contrib_9.9.9_linux_amd64.tar.gz", "otelcol-contrib", body)
    return tgz, hashlib.sha256(tgz.read_bytes()).hexdigest(), body


def _mon_extra(tmp_path):
    extra = _env_vars(tmp_path)
    extra["otelcol_alive_grace_seconds"] = 0
    tgz, sha, _ = _fake_otel_release(tmp_path)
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
    return _play(tmp_path, tasks, extra, check=check, tags=tags, path_env=_fakebin(tmp_path))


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
    assert (opt / "otelcol-contrib").read_bytes() == _fake_otel_release(tmp_path)[2]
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
    tgz = _release_tar(tmp_path, "otelcol-contrib_9.9.10_linux_amd64.tar.gz", "otelcol-contrib", body)
    cache = tmp_path / "cache" / "otelcol-contrib" / "9.9.10"
    cache.mkdir(parents=True)
    shutil.copy(tgz, cache / tgz.name)
    extra["host_agents_versions"] = {
        "default": dict(extra["host_agents_versions"]["default"], otelcol_contrib="9.9.10")
    }
    extra["host_agents_checksums"] = {
        "otelcol_contrib": {"9.9.10": {"amd64": hashlib.sha256(tgz.read_bytes()).hexdigest()}}
    }
    res = _play(
        tmp_path,
        [{"ansible.builtin.import_role": {"name": "ppzxc.provisioning.monitoring", "tasks_from": "legacy.yml"}}],
        extra,
        path_env=_fakebin(tmp_path),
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
        for t in _tasks(path):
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
    blocks = {b["name"]: set(b["tags"]) for b in _yaml(MON / "tasks" / "legacy.yml") if "block" in b}
    assert blocks == {
        "Install otelcol on CentOS 6/7": {"agents_install", "otel"},
        "Apply otelcol configuration on CentOS 6/7": {"agents_config", "otel"},
        "Enable otelcol service on CentOS 6/7": {"agents_install", "otel"},
    }


@pytest.mark.spec("MON-208")
@pytest.mark.spec("MON-209")
def test_every_binary_include_passes_tags_with_apply_and_calls_the_shared_role():
    for t in _tasks(MON / "tasks" / "legacy.yml"):
        inc = t.get("ansible.builtin.include_role")
        if inc:
            assert inc["name"] == "ppzxc.provisioning.agent_binary" and inc["apply"]["tags"], t["name"]
            assert inc["tasks_from"] in ("raw_deliver", "raw_switch")


@pytest.mark.spec("MON-206")
@pytest.mark.spec("MON-213")
def test_secret_files_are_raw_secret_and_unit_is_notifying():
    v = _task(MON / "tasks" / "legacy.yml", "[MON-206]")["vars"]
    assert v["_raw_secret"] is True and v["_raw_mode"] == "0600"
    unit = _task(MON / "tasks" / "legacy.yml", "[MON-213]")["vars"]
    assert unit["_raw_handler"] == ["Reload systemd daemon (raw)", "Restart otelcol-contrib (raw)"]
    names = [t["name"] for t in _tasks(MON / "tasks" / "legacy.yml") if "name" in t]
    assert names.index(next(n for n in names if n.startswith("[MON-209]"))) < names.index(
        next(n for n in names if n.startswith("[MON-213]"))
    )  # symlink before unit
    assert names.index(next(n for n in names if n.startswith("[MON-207]"))) < names.index(
        next(n for n in names if n.startswith("[MON-209]"))
    )  # validate before symlink
    handlers = [h["name"] for h in _yaml(MON / "handlers" / "main.yml")]
    assert "Reload systemd daemon (raw)" in handlers and "Restart otelcol-contrib (raw)" in handlers


def _gated_ids(path):
    """(SPEC-ID, effective OS gate) for every task in a legacy file; the gate is the task's own os_path condition."""
    out = []
    for t in _tasks(path):
        if not t.get("name", "").startswith("[") or "block" in t:
            continue
        conds = t.get("when", [])
        conds = conds if isinstance(conds, list) else [conds]
        gate = next((c.split("== ")[1].strip("'") for c in conds if str(c).startswith("host_agents_os_path == ")), None)
        out.append((t["name"].split("]")[0].lstrip("["), gate))
    return out


def test_spec_id_bands_follow_the_os_gate_of_each_legacy_task():
    # 1xx = CentOS 6 only, 2xx = CentOS 7 only or shared by both legacy paths (ADR-0006 §3).
    mon = _gated_ids(MON / "tasks" / "legacy.yml")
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
        for spec_id, gate in _gated_ids(path):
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
    env = _fakebin(tmp_path)
    for name, body in (fake or {}).items():
        (tmp_path / "fakebin" / name).write_text(body)
        (tmp_path / "fakebin" / name).chmod(0o755)
    tasks = [{"ansible.builtin.import_role": {"name": "ppzxc.provisioning.monitoring", "tasks_from": "legacy.yml"}}]
    return _play(tmp_path, tasks, extra, check=check, path_env=env)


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
