"""테스트 공용 도우미: 경로 상수, YAML·태스크 읽기, PATH 스텁, 모니터링 템플릿 렌더, 가짜 otelcol 릴리스."""

import grp
import gzip
import hashlib
import io
import os
import pwd
import tarfile
from pathlib import Path

import jinja2
import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
PROVISIONING = ROOT_DIR / "collections" / "ansible_collections" / "ppzxc" / "provisioning"
ROLES = PROVISIONING / "roles"
MON = ROLES / "monitoring"
AGENT = ROLES / "agent_binary"
RAWP = ROLES / "raw_provisioning"

# 실행 사용자·그룹(`id -un`/`id -gn`과 같다)
OWNER = pwd.getpwuid(os.geteuid()).pw_name
GROUP = grp.getgrgid(os.getegid()).gr_name


def scp_stub(tmp_path):
    """scp 대용 본문: 마지막 인자의 `host:path`에서 path로 복사하고 호출을 <tmp_path>/scp.log에 남긴다."""
    return (
        f'echo "$@" >> {tmp_path}/scp.log\nfor a; do last="$a"; done\n'
        'src=""; for a; do prev="$src"; src="$a"; done\ncp "$prev" "${last#*:}"'
    )


def load_yaml(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def flat_tasks(items):
    """block/always/rescue 안쪽까지 펼친 태스크를 차례로 낸다(블록 태스크 자신도 낸다)."""
    for t in items:
        yield t
        for key in ("block", "always", "rescue"):
            yield from flat_tasks(t.get(key) or [])


def load_tasks(path):
    return list(flat_tasks(load_yaml(path)))


def task_named(path, prefix):
    return next(t for t in load_tasks(path) if t.get("name", "").startswith(prefix))


def stub_bin(tmp_path, scripts, dirname="bin"):
    """tmp_path/<dirname>에 `name: 셸 본문` 스텁 실행 파일을 쓰고 그 디렉터리를 돌려준다."""
    bindir = tmp_path / dirname
    bindir.mkdir(exist_ok=True)
    for name, body in scripts.items():
        f = bindir / name
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o755)
    return bindir


def render_monitoring_template(name):
    """모니터링 롤의 템플릿을 롤 기본값만으로 렌더한다."""
    defaults = load_yaml(MON / "defaults" / "main.yml")
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(MON / "templates")), undefined=jinja2.StrictUndefined)
    return env.get_template(name).render(**defaults)


def release_tar(tmp_path, name, member, body):
    """Deterministic tarball (fixed gzip/tar mtimes) so repeated runs see the same SHA256."""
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


def fake_otel_release(tmp_path, version="9.9.9", body=None):
    """(tgz, sha256, 본문): `validate`와 `--version`에만 답하는 가짜 otelcol-contrib 릴리스."""
    body = body or (
        b'#!/bin/sh\n[ "$1" = validate ] && exit 0\n[ "$1" = --version ] && echo otelcol-contrib '
        + version.encode()
        + b" && exit 0\nexit 3\n"
    )
    tgz = release_tar(tmp_path, f"otelcol-contrib_{version}_linux_amd64.tar.gz", "otelcol-contrib", body)
    return tgz, hashlib.sha256(tgz.read_bytes()).hexdigest(), body
