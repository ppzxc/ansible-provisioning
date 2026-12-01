"""고정 바이너리 배포(roles/agent_binary: fetch·deliver·switch)를 실제로 돌린다(MON-040~056).

모듈은 로컬 연결의 tmp 루트(opt·bin·cache)에 적용하고, 릴리스는 시험이 만든 가짜 tarball/bz2다. monitoring과 backup이 같은
태스크를 `include_role ... tasks_from`으로 부르므로 시험도 그 방식으로 부른다.
원본: infra-automation tests/test_host_agents.py(Pinned binary delivery).
"""

import bz2
import hashlib
import shutil
import subprocess
import tarfile

import pytest
import yaml
from _helpers import GROUP, OWNER, PROVISIONING, ROOT_DIR

ROLE = "ppzxc.provisioning.agent_binary"


def _make_release(tmp_path, version, fmt="tar"):
    """가짜 릴리스. 같은 버전은 같은 바이트라 반복 실행이 같은 SHA256을 본다."""
    if fmt == "bz2":
        path = tmp_path / f"fake-agent_{version}_linux_amd64.bz2"
        if not path.exists():
            path.write_bytes(bz2.compress(f"#!/bin/sh\necho v{version}\n".encode()))
    else:
        path = tmp_path / f"fake-agent_{version}_linux_amd64.tar.gz"
        if not path.exists():
            src = tmp_path / f"src-{version}"
            src.mkdir(exist_ok=True)
            exe = src / "fake-agent"
            exe.write_text(f"#!/bin/sh\necho v{version}\n")
            exe.chmod(0o755)
            with tarfile.open(path, "w:gz") as t:
                t.add(exe, arcname="fake-agent")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _deliver(
    tmp_path, version, sha=None, check=False, fmt="tar", extra_vars=None, handler="Restart fake", bare_switch=False
):
    release, real = _make_release(tmp_path, version, fmt)
    call_vars = {
        "_deliver_agent": "fake-agent",
        "_deliver_binary": "fake-agent",
        "_deliver_version": version,
        "_deliver_url": f"file://{release}",
        "_deliver_sha256": sha or real,
        "_deliver_handler": handler,
        **({"_deliver_format": fmt} if fmt != "tar" else {}),
    }
    bare_vars = {k: call_vars[k] for k in ("_deliver_binary", "_deliver_handler")}
    play_vars = {
        "host_agents_os_arch": "amd64",
        "host_agents_cache_dir": str(tmp_path / "cache"),
        "host_agents_install_root": str(tmp_path / "opt"),
        "host_agents_bin_dir": str(tmp_path / "bin"),
        "host_agents_owner": OWNER,
        "host_agents_group": GROUP,
        **(extra_vars or {}),
    }
    pb = tmp_path / "deliver.yml"
    pb.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "become": False,
                    "tasks": [
                        {"ansible.builtin.include_role": {"name": ROLE, "tasks_from": f}, "vars": v}
                        # monitoring은 switch에 바이너리·핸들러만 넘긴다(나머지는 deliver가 남긴 fact).
                        for f, v in (("deliver", call_vars), ("switch", bare_vars if bare_switch else call_vars))
                    ],
                    "handlers": [{"name": "Restart fake", "ansible.builtin.debug": {"msg": "HANDLER-RAN"}}],
                }
            ]
        )
    )
    (tmp_path / "bin").mkdir(exist_ok=True)
    # 롤 vars(install_root 등)는 play vars보다 우선한다: 시험 경로는 extra vars로 준다.
    (tmp_path / "extra.yml").write_text(yaml.safe_dump(play_vars))
    cmd = ["ansible-playbook", "-i", "localhost,", str(pb), "-e", f"@{tmp_path / 'extra.yml'}"]
    cmd += ["--check", "--diff"] if check else []
    return subprocess.run(
        cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=ROOT_DIR, timeout=180, check=False
    )


def _link_version(tmp_path):
    return (tmp_path / "bin" / "fake-agent").readlink().parent.name


def _kept(tmp_path):
    return sorted(p.name for p in (tmp_path / "opt" / "fake-agent").iterdir() if p.is_dir())


@pytest.mark.spec("MON-040")
@pytest.mark.spec("MON-041")
@pytest.mark.spec("MON-042")
@pytest.mark.spec("MON-043")
@pytest.mark.spec("MON-044")
@pytest.mark.spec("MON-046")
@pytest.mark.spec("MON-047")
@pytest.mark.spec("MON-048")
@pytest.mark.spec("MON-049")
@pytest.mark.spec("MON-051")
def test_delivery_installs_versioned_dir_and_symlink_and_a_rerun_changes_nothing(tmp_path):
    r = _deliver(tmp_path, "1.0.0")
    assert r.returncode == 0, r.stdout + r.stderr
    link = tmp_path / "bin" / "fake-agent"
    assert link.is_symlink()
    assert link.readlink() == tmp_path / "opt" / "fake-agent" / "1.0.0" / "fake-agent"
    assert (tmp_path / "cache" / "fake-agent" / "1.0.0" / "amd64" / "fake-agent").exists()
    assert "HANDLER-RAN" in r.stdout
    again = _deliver(tmp_path, "1.0.0")
    assert again.returncode == 0 and "changed=0" in again.stdout
    assert "HANDLER-RAN" not in again.stdout


@pytest.mark.spec("MON-041")
def test_delivery_checksum_mismatch_fails_before_any_install(tmp_path):
    r = _deliver(tmp_path, "1.0.0", sha="0" * 64)
    assert r.returncode != 0
    assert not (tmp_path / "bin" / "fake-agent").exists()
    assert not (tmp_path / "opt" / "fake-agent" / "1.0.0").exists()


@pytest.mark.spec("MON-052")
@pytest.mark.spec("MON-053")
def test_delivery_upgrade_keeps_only_previous_version(tmp_path):
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        assert _deliver(tmp_path, v).returncode == 0
    assert _kept(tmp_path) == ["1.1.0", "1.2.0"]
    assert _link_version(tmp_path) == "1.2.0"


@pytest.mark.spec("MON-053")
def test_delivery_rerun_of_current_version_keeps_the_previous_version(tmp_path):
    for v in ("1.0.0", "1.1.0", "1.1.0"):
        assert _deliver(tmp_path, v).returncode == 0
    assert _kept(tmp_path) == ["1.0.0", "1.1.0"]


@pytest.mark.spec("MON-050")
def test_delivery_preserves_preexisting_regular_file_binary(tmp_path):
    legacy = tmp_path / "bin" / "fake-agent"
    legacy.parent.mkdir()
    legacy.write_text("old-0.108.0")
    r = _deliver(tmp_path, "1.0.0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert legacy.is_symlink()
    assert (tmp_path / "opt" / "fake-agent" / "legacy-fake-agent").read_text() == "old-0.108.0"


@pytest.mark.spec("MON-050")
@pytest.mark.parametrize("check", [False, True])
def test_switch_after_deliver_works_when_the_caller_passes_only_binary_and_handler(tmp_path, check):
    """monitoring 호출 방식. 건너뛴 재계산 태스크가 deliver의 _deliver_current를 덮어쓰면 MON-050이 stat 없음으로 죽는다."""
    r = _deliver(tmp_path, "1.0.0", check=check, bare_switch=True)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.spec("MON-045")
def test_delivery_check_mode_reports_version_change_without_changing_host(tmp_path):
    assert _deliver(tmp_path, "1.0.0").returncode == 0
    r = _deliver(tmp_path, "1.1.0", check=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "fake-agent: 1.0.0" in r.stdout and "-> 1.1.0" in r.stdout
    assert _link_version(tmp_path) == "1.0.0"
    assert not (tmp_path / "opt" / "fake-agent" / "1.1.0" / "fake-agent").exists()


@pytest.mark.spec("MON-055")
@pytest.mark.spec("MON-056")
@pytest.mark.skipif(shutil.which("bunzip2") is None, reason="컨트롤러에 bzip2가 없다(CI 러너에는 있다)")
def test_a_single_file_bz2_release_is_decompressed_into_an_executable_binary(tmp_path):
    r = _deliver(tmp_path, "2.0.0", fmt="bz2")
    assert r.returncode == 0, r.stdout + r.stderr
    pushed = tmp_path / "opt" / "fake-agent" / "2.0.0" / "fake-agent"
    assert pushed.read_text() == "#!/bin/sh\necho v2.0.0\n" and pushed.stat().st_mode & 0o111
    assert not list((tmp_path / "cache").rglob("*.part"))  # 부분 파일이 캐시에 남지 않는다


def test_the_version_table_is_shared_with_every_role_that_depends_on_agent_binary():
    """backup이 같은 표를 읽는다(BAK-001): 표는 agent_binary vars에만 있고 monitoring은 의존성으로 본다."""
    meta = yaml.safe_load((PROVISIONING / "roles" / "monitoring" / "meta" / "main.yml").read_text())
    assert {"role": "ppzxc.provisioning.agent_binary"} in meta["dependencies"]
    table = yaml.safe_load((PROVISIONING / "roles" / "agent_binary" / "vars" / "main.yml").read_text())
    for role in ("monitoring", "backup"):
        path = PROVISIONING / "roles" / role / "vars" / "main.yml"
        own = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
        assert not {"host_agents_versions", "host_agents_checksums"} & set(own)
    ver = table["host_agents_versions"]["default"]["otelcol_contrib"]
    sums = table["host_agents_checksums"]["otelcol_contrib"][ver]
    assert set(sums) == {"amd64", "arm64"}
    assert all(len(h) == 64 and int(h, 16) >= 0 for h in sums.values())
