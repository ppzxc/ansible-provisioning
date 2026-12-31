"""백업 전 OpenBao raft 스냅샷 (#45).

Asset 문서 `agents.backup.openbao_snapshot.url`이 있으면 백업 직전에 스냅샷을 받아 백업한다. 입력이 없는 호스트는 바뀌지 않는다.
스크립트는 로컬 HTTP 서버가 흉내 낸 OpenBao로 시험한다.
"""

import hashlib
import io
import json
import shutil
import stat
import subprocess
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import test_host_agents_inputs as base
import yaml
from _helpers import load_tasks
from test_backup import ROLE, _render, _run, _task, _vars

SNAPSHOT = ROLE / "files" / "host-agents-openbao-snapshot.sh"
ROLE_ID, SECRET_ID = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
URL = "https://openbao.example.com"
STEP = f"/usr/local/sbin/host-agents-openbao-snapshot /var/backups/host-agents-openbao {URL}"


def _archive(state=b"state", digest=None):
    sums = f"{digest or hashlib.sha256(state).hexdigest()}  state.bin\n".encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in (("state.bin", state), ("SHA256SUMS", sums)):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.fixture
def bao():
    """(url, state). state['body']는 스냅샷 응답 본문, state['status']는 그 상태 코드다."""
    state = {"body": _archive(), "status": 200}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            ok = self.path == "/v1/auth/approle/login" and body == {"role_id": ROLE_ID, "secret_id": SECRET_ID}
            self._send(200 if ok else 400, b'{"auth":{"client_token":"b.tok","policies":["x"]}}' if ok else b"{}")

        def do_GET(self):
            ok = self.path == "/v1/sys/storage/raft/snapshot" and self.headers["X-Vault-Token"] == "b.tok"
            self._send(state["status"] if ok else 403, state["body"])

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", state
    server.shutdown()
    server.server_close()


def _snapshot(tmp_path, url, secret_id=SECRET_ID):
    env = {"PATH": "/usr/bin:/bin", "BAO_SNAPSHOT_ROLE_ID": ROLE_ID, "BAO_SNAPSHOT_SECRET_ID": secret_id}
    return subprocess.run(
        ["/bin/sh", str(SNAPSHOT), str(tmp_path / "snap"), url], env=env, capture_output=True, text=True, timeout=60
    )


# --- 스냅샷 스크립트 -------------------------------------------------------------------------------------------


@pytest.mark.spec("BAK-037")
def test_a_verified_snapshot_is_saved_privately(tmp_path, bao):
    url, state = bao
    res = _snapshot(tmp_path, url)
    assert res.returncode == 0, res.stderr
    (snap,) = (tmp_path / "snap").iterdir()
    assert snap.name == "openbao.snap" and snap.read_bytes() == state["body"]
    assert stat.S_IMODE(snap.stat().st_mode) == 0o600 and stat.S_IMODE(snap.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize("case", ["secret", "empty_secret", "status", "checksum", "truncated", "down"])
def test_a_failure_fails_the_script_and_leaves_no_file_and_prints_no_secret(tmp_path, bao, case):
    url, state = bao
    assert _snapshot(tmp_path, url).returncode == 0  # 이전 스냅샷도 남지 않아야 한다
    secret = {"secret": ROLE_ID, "empty_secret": ""}.get(case, SECRET_ID)
    if case == "status":
        state["status"] = 500
    elif case == "checksum":
        state["body"] = _archive(digest="0" * 64)
    elif case == "truncated":
        state["body"] = state["body"][:60]
    elif case == "down":
        url = "http://127.0.0.1:1"
    res = _snapshot(tmp_path, url, secret)
    assert res.returncode != 0 and "openbao snapshot:" in res.stderr
    assert list((tmp_path / "snap").iterdir()) == []
    assert ROLE_ID not in res.stdout + res.stderr and SECRET_ID not in res.stdout + res.stderr


def test_the_script_is_valid_posix_sh():
    assert subprocess.run([shutil.which("dash") or "/bin/sh", "-n", str(SNAPSHOT)]).returncode == 0


# --- 입력 ------------------------------------------------------------------------------------------------------


def _resolve(value, **secrets):
    agents = {"backup": {"openbao_snapshot": value}}
    return base.host_agents_resolve_inputs(agents, {**base.REQUIRED, **secrets}, [], [], ["/etc"], "inventory/assets/h")


IDS = {"openbao_snapshot_role_id": ROLE_ID, "openbao_snapshot_secret_id": SECRET_ID}


def test_the_url_is_resolved_and_absent_input_needs_no_secret():
    assert _resolve(None)["errors"] == [] and _resolve(None)["backup_openbao_snapshot_url"] == ""
    res = _resolve({"url": URL}, **IDS)
    assert res["errors"] == [] and res["backup_openbao_snapshot_url"] == URL


@pytest.mark.parametrize("bad", ["http://a.example.com", URL + "/v1", URL + "\n", "", None])
def test_a_bad_url_is_an_error_naming_the_key(bad):
    errors = _resolve({"url": bad}, **IDS)["errors"]
    assert len(errors) == 1 and "agents.backup.openbao_snapshot" in errors[0]


def test_missing_or_malformed_login_values_are_errors_without_the_value():
    errors = _resolve({"url": URL}, openbao_snapshot_secret_id="bad'value")["errors"]
    assert len(errors) == 2 and "bad'value" not in str(errors)


# --- 렌더링과 배포 ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["", URL])
def test_the_step_and_the_login_values_are_rendered_only_when_the_input_is_set(tmp_path, url):
    over = {
        "host_agents_inputs": {"backup_pre_hooks": ["hook"], "backup_openbao_snapshot_url": url},
        "host_agents_secrets": {"rustfs_access_key": "a", "rustfs_secret_key": "b", **IDS},
    }
    profile = yaml.safe_load(_render(tmp_path, "profiles.yaml.j2", "p.yaml", **over))["default"]
    assert profile["backup"]["run-before"][1:] == ([STEP, "hook"] if url else ["hook"])
    env = _render(tmp_path, "restic.env.j2", "env", **over)
    assert (f"BAO_SNAPSHOT_SECRET_ID='{SECRET_ID}'" in env) is bool(url)


@pytest.mark.spec("BAK-012")
@pytest.mark.parametrize("url", ["", URL])
def test_the_snapshot_directory_is_a_backup_source_only_when_the_input_is_set(tmp_path, url):
    out = tmp_path / "out.json"
    tasks = [
        {"ansible.builtin.set_fact": {"_backup_conditional": {"results": []}}},
        dict(_task("[BAK-012]")),
        {"ansible.builtin.copy": {"dest": str(out), "content": "{{ backup_sources | to_json }}"}},
    ]
    inputs = {"backup_paths": ["/etc"], "backup_exclude_paths": [], "backup_openbao_snapshot_url": url}
    facts = {
        "host_agents_os_family": "RedHat",
        "host_agents_os_major_version": "9",
        "host_agents_is_legacy": False,
    }
    res = _run(tmp_path, tasks, _vars(host_agents_inputs=inputs, **facts))
    assert res.returncode == 0, res.stdout + res.stderr
    assert json.loads(out.read_text()) == ["/etc"] + (["/var/backups/host-agents-openbao"] if url else [])


@pytest.mark.spec("BAK-036")
@pytest.mark.parametrize(("tools", "ok"), [(["curl", "tar", "gzip", "sha256sum"], True), (["curl"], False)])
def test_deploy_stops_when_a_needed_command_is_missing(tmp_path, tools, ok):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in tools:
        (bindir / name).symlink_to("/bin/true")
    task = _task("[BAK-036]")
    script = task["ansible.builtin.shell"].replace("{{ inventory_hostname }}", "h1")
    res = subprocess.run(["/bin/sh", "-c", script], env={"PATH": str(bindir)}, capture_output=True, text=True)
    assert (res.returncode == 0) is ok and (ok or "tar" in res.stderr)
    assert "backup_openbao_snapshot_url" in str(task["when"])


@pytest.mark.spec("BAK-037")
@pytest.mark.spec("BAK-038")
def test_the_script_and_the_private_directory_are_deployed_only_when_the_input_is_set():
    script, directory = _task("[BAK-037]"), _task("[BAK-038]")
    assert script["ansible.builtin.copy"]["mode"] == "0755"
    assert directory["ansible.builtin.file"]["mode"] == "0700"
    assert "backup_openbao_snapshot_url" in script["when"] and "backup_openbao_snapshot_url" in directory["when"]


@pytest.mark.spec("BAK-223")
def test_the_raw_path_refuses_the_input(tmp_path):
    task = next(t for t in load_tasks(ROLE / "tasks" / "legacy.yml") if t.get("name", "").startswith("[BAK-223]"))
    assert _run(tmp_path, [dict(task)], _vars(host_agents_inputs={})).returncode == 0
    inputs = {"backup_openbao_snapshot_url": URL}
    assert _run(tmp_path, [dict(task)], _vars(host_agents_inputs=inputs)).returncode != 0
