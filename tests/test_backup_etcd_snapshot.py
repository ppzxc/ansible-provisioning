"""백업 전 etcd 스냅샷 (#45).

호스트별 입력 `backup_etcd_snapshots`(etcd 컨테이너 이름 목록)가 있으면 백업 직전에 스냅샷을 만들어 백업한다. 입력이 없는 호스트는 바뀌지 않는다.
스크립트는 가짜 docker로 시험한다: `docker run`의 볼륨 대응을 풀어 스냅샷 파일을 쓰고, 단계별 실패를 흉내 낸다.
"""

import json
import os
import shutil
import stat
import subprocess

import pytest
import test_host_agents_inputs as base
import yaml
from _helpers import load_tasks
from test_backup import HOOK, ROLE, _render, _run, _task, _vars, needs_restic

SNAPSHOT = ROLE / "files" / "host-agents-etcd-snapshot.sh"

FAKE_DOCKER = r"""#!/bin/sh
echo "$*" >>"$FAKE_LOG"
if [ "$1" = inspect ]; then
    for name; do :; done
    [ "$name" != missing ] || { echo "No such container" >&2; exit 1; }
    case "$*" in *State.Running*) [ "$name" != stopped ] && echo true || echo false ;; *) echo "sha256:image-of-$name" ;; esac
    exit 0
fi
while [ "$1" != --entrypoint ]; do [ "$1" = -v ] && dir=${2%:/snapshot}; shift; done
file="$dir/${6#/snapshot/}"
case "$2" in
etcdctl) echo data >"$file.part"; [ "$FAKE_FAIL" != save ] || exit 1; mv "$file.part" "$file" ;;
etcdutl) [ "$FAKE_FAIL" != status ] ;;
esac
"""


def _env(tmp_path, fail=""):
    bindir = tmp_path / "fakebin"
    bindir.mkdir(exist_ok=True)
    (bindir / "docker").write_text(FAKE_DOCKER)
    (bindir / "docker").chmod(0o755)
    return {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "FAKE_LOG": str(tmp_path / "docker.log"),
        "FAKE_FAIL": fail,
    }


def _snapshot(tmp_path, *containers, fail=""):
    return subprocess.run(
        ["/bin/sh", str(SNAPSHOT), str(tmp_path / "snap"), *containers],
        env=_env(tmp_path, fail),
        capture_output=True,
        text=True,
        timeout=60,
    )


def _files(tmp_path):
    return sorted(p.name for p in (tmp_path / "snap").iterdir())


# --- 입력 ------------------------------------------------------------------------------------------------------


def _resolve(value):
    return base._filter({**base.REQUIRED, "backup_etcd_snapshots": value}, [], [], ["/etc"], "inventory/assets/h")


def test_the_input_is_a_deduplicated_list_of_container_names():
    res = _resolve([{"container": "kv-etcd-1"}, {"container": "kv-etcd-1"}, {"container": "b"}])
    assert res["errors"] == [] and res["backup_etcd_snapshots"] == ["kv-etcd-1", "b"]
    assert _resolve(None)["backup_etcd_snapshots"] == []


@pytest.mark.parametrize("bad", ["-v", "a b", "a;b", "../x", "a/b", ""])
def test_an_unsafe_container_name_is_an_error_naming_the_key(bad):
    errors = _resolve([{"container": bad}])["errors"]
    assert len(errors) == 1 and "agents.backup.etcd_snapshots" in errors[0]


# --- 렌더링 ----------------------------------------------------------------------------------------------------


def _profile(tmp_path, **inputs):
    text = _render(tmp_path, "profiles.yaml.j2", "p.yaml", host_agents_inputs={"backup_pre_hooks": ["hook"], **inputs})
    return yaml.safe_load(text)["default"]["backup"]["run-before"]


def test_the_snapshot_step_runs_after_sqlite_and_before_the_pre_hooks_only_when_the_input_is_set(tmp_path):
    start = "/usr/local/sbin/host-agents-backup-event start"
    assert _profile(tmp_path) == _profile(tmp_path, backup_etcd_snapshots=[]) == [start, "hook"]
    steps = _profile(tmp_path, backup_sqlite_snapshots=["/data/a.db"], backup_etcd_snapshots=["kv-etcd-1", "b"])
    assert "sqlite" in steps[1]
    assert steps[2:] == ["/usr/local/sbin/host-agents-etcd-snapshot /var/backups/host-agents-etcd kv-etcd-1 b", "hook"]


@pytest.mark.spec("BAK-012")
def test_the_snapshot_directory_is_a_backup_source_only_when_the_input_is_set(tmp_path):
    out = tmp_path / "out.json"
    for names, expected in (([], ["/etc"]), (["kv-etcd-1"], ["/etc", "/var/backups/host-agents-etcd"])):
        tasks = [
            {"ansible.builtin.set_fact": {"_backup_conditional": {"results": []}}},
            dict(_task("[BAK-012]")),
            {"ansible.builtin.copy": {"dest": str(out), "content": "{{ backup_sources | to_json }}"}},
        ]
        inputs = {"backup_paths": ["/etc"], "backup_exclude_paths": [], "backup_etcd_snapshots": names}
        res = _run(
            tmp_path,
            tasks,
            _vars(
                host_agents_inputs=inputs,
                host_agents_os_family="RedHat",
                host_agents_os_major_version="9",
                host_agents_is_legacy=False,
            ),
        )
        assert res.returncode == 0, res.stdout + res.stderr
        assert json.loads(out.read_text()) == expected


# --- 배포 태스크 -----------------------------------------------------------------------------------------------


@pytest.mark.spec("BAK-033")
@pytest.mark.parametrize(("name", "ok"), [("kv-etcd-1", True), ("stopped", False), ("missing", False)])
def test_deploy_stops_with_a_clear_error_when_the_container_is_not_running(tmp_path, name, ok):
    res = _run(
        tmp_path,
        [dict(_task("[BAK-033]"))],
        _vars(host_agents_inputs={"backup_etcd_snapshots": [name]}, host_agents_os_path="modern"),
        extra_env=_env(tmp_path),
    )
    out = res.stdout + res.stderr
    assert (res.returncode == 0) is ok, out
    assert ok or "agents.backup.etcd_snapshots" in out


@pytest.mark.spec("BAK-034")
@pytest.mark.spec("BAK-035")
def test_the_script_and_the_private_directory_are_deployed_only_when_the_input_is_set():
    script, directory = _task("[BAK-034]"), _task("[BAK-035]")
    assert script["ansible.builtin.copy"]["mode"] == "0755"
    assert directory["ansible.builtin.file"]["mode"] == "0700"
    assert "backup_etcd_snapshots" in script["when"] and "backup_etcd_snapshots" in directory["when"]


@pytest.mark.spec("BAK-223")
@pytest.mark.parametrize("names", [[], ["kv-etcd-1"]])
def test_the_raw_path_refuses_the_input(tmp_path, names):
    task = next(t for t in load_tasks(ROLE / "tasks" / "legacy.yml") if t.get("name", "").startswith("[BAK-223]"))
    res = _run(tmp_path, [dict(task)], _vars(host_agents_inputs={"backup_etcd_snapshots": names}))
    assert (res.returncode == 0) is (not names), res.stdout + res.stderr


# --- 스냅샷 스크립트 -------------------------------------------------------------------------------------------


@pytest.mark.spec("BAK-034")
def test_each_container_gets_a_verified_private_snapshot_made_with_its_own_image(tmp_path):
    res = _snapshot(tmp_path, "a", "b")
    assert res.returncode == 0, res.stderr
    assert _files(tmp_path) == ["a.etcd-snapshot", "b.etcd-snapshot"]
    assert stat.S_IMODE((tmp_path / "snap").stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "snap" / "a.etcd-snapshot").stat().st_mode) == 0o600
    runs = [ln for ln in (tmp_path / "docker.log").read_text().splitlines() if ln.startswith("run ")]
    assert "--network container:a " in runs[0] and "etcdctl sha256:image-of-a snapshot save" in runs[0]
    assert "--network none " in runs[1] and "etcdutl sha256:image-of-a snapshot status" in runs[1]
    assert all("--rm" in ln and "--pull never" in ln for ln in runs)


@pytest.mark.parametrize("fail", ["save", "status"])
def test_a_failed_step_fails_the_script_and_leaves_no_file_not_even_the_previous_snapshot(tmp_path, fail):
    assert _snapshot(tmp_path, "a").returncode == 0
    assert _snapshot(tmp_path, "a", fail=fail).returncode != 0
    assert _files(tmp_path) == []


def test_a_missing_container_fails_the_script_but_the_others_are_still_saved(tmp_path):
    res = _snapshot(tmp_path, "missing", "a")
    assert res.returncode != 0 and "missing" in res.stderr
    assert _files(tmp_path) == ["a.etcd-snapshot"]


def test_the_script_is_valid_posix_sh():
    assert subprocess.run([shutil.which("dash") or "/bin/sh", "-n", str(SNAPSHOT)]).returncode == 0


@needs_restic
@pytest.mark.parametrize("fail", ["", "status"])
def test_the_snapshot_is_in_the_backup_and_a_failed_one_makes_the_backup_result_fail(tmp_path, fail):
    (tmp_path / "pw").write_text("pw")
    snap = tmp_path / "snap"
    snap.mkdir()
    _render(
        tmp_path,
        "profiles.yaml.j2",
        "p.yaml",
        backup_repository=str(tmp_path / "repo"),
        backup_password_path=str(tmp_path / "pw"),
        backup_cache_dir=str(tmp_path / "cache"),
        backup_status_file=str(tmp_path / "status.json"),
        backup_sources=[str(snap)],
        backup_excludes=[],
        backup_event_script_path=str(HOOK),
        backup_etcd_snapshot_script_path=str(SNAPSHOT),
        backup_etcd_snapshot_dir=str(snap),
        backup_restic_binary=shutil.which("restic"),
        host_agents_inputs={"backup_pre_hooks": [], "backup_etcd_snapshots": ["a"]},
    )
    log = tmp_path / "b.jsonl"
    env = {
        **os.environ,
        **_env(tmp_path, fail),
        "BACKUP_EVENT_LOG": str(log),
        "BACKUP_EVENT_START_FILE": str(tmp_path / "s"),
    }

    def run(*cmd):
        args = ["resticprofile", "-f", "yaml", "-c", str(tmp_path / "p.yaml"), "-n", "default", *cmd]
        return subprocess.run(args, env=env, capture_output=True, text=True)

    assert run("init").returncode == 0
    res = run("backup")
    assert (res.returncode == 0) is (not fail), res.stdout + res.stderr
    assert json.loads(log.read_text().splitlines()[-1])["success"] is (not fail)
    if not fail:
        assert "a.etcd-snapshot" in run("ls", "latest").stdout
