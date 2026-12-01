"""Service Address Pin(playbooks/host_agents.yml 경유): hosts 파일 블록, 사전 검증, 도달 확인, --check, 태그, Backup Only.

실제 `ansible-playbook`을 돌린다. 호스트는 local 연결이고 hosts 파일은 호스트별 임시 파일이다(소유는 실행 사용자 — root:root 확인은
molecule 시나리오 service_address_pin이 한다). Service는 이 프로세스 안의 가짜 HTTPS 응답자(자체 서명 인증서, CURL_CA_BUNDLE로 신뢰)다.
단언은 hosts 파일 내용·권한·mtime, 실행 결과(recap)만 본다.
"""

import datetime
import grp
import http.server
import os
import pwd
import re
import ssl
import subprocess
import threading
from pathlib import Path

import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ROOT_DIR = Path(__file__).resolve().parent.parent
ENTRY = ROOT_DIR / "playbooks" / "host_agents.yml"
O2, S3 = "o2.example.test", "s3.example.test"
BEGIN, END = "# BEGIN ppzxc.provisioning service-address-pin", "# END ppzxc.provisioning service-address-pin"
BASE_LINES = "127.0.0.1 localhost\n192.0.2.200 other.example.test\n"
SECRETS = {
    "ingest_token": "fake-token-0003",
    "rustfs_access_key": "fake-access-0004",
    "rustfs_secret_key": "fake-secret-0005",
    "restic_password": "fake-restic-0006",
}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # 상태는 일부러 500: 도달 확인은 HTTP 상태를 보지 않는다
        self.send_response(500)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def responder(tmp_path_factory):
    """(포트, CA 번들 경로). 127.0.0.1에서 두 Service 이름용 인증서로 HTTPS를 연다."""
    d = tmp_path_factory.mktemp("tls")
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, O2)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(O2), x509.DNSName(S3)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    (d / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (d / "key.pem").write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "cert.pem", d / "key.pem")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], d / "cert.pem"
    server.shutdown()


class Env:
    """호스트 → 임시 hosts 파일, 호스트별 Pin 선언, 실행."""

    def __init__(self, tmp_path, responder):
        self.tmp, (self.port, self.ca) = tmp_path, responder
        self.files: dict[str, Path] = {}
        self.pins: dict[str, list | None] = {}
        self.backup_only: set[str] = set()
        self.raw: set[str] = set()

    def host(self, name, pins=None, backup_only=False, raw=False):
        f = self.tmp / f"hosts-{name}"
        f.write_text(BASE_LINES)
        f.chmod(0o600)
        self.files[name] = f
        self.pins[name] = pins
        if backup_only:
            self.backup_only.add(name)
        if raw:
            self.raw.add(name)

    def run(self, *args, tags=None, pins=None):
        user, group = pwd.getpwuid(os.getuid()).pw_name, grp.getgrgid(os.getgid()).gr_name
        docs = {
            "inventory/assets/+": {"description": "Fake host"},
            "secrets/assets/+/agents": SECRETS,
            "inventory/services/openobserve": {"url": f"https://{O2}:{self.port}", "org": "fake-org"},
            "inventory/services/rustfs": {"url": f"https://{S3}:{self.port}", "region": "fake-region-1"},
        }
        hosts, backup = {}, {}
        for h, f in self.files.items():
            hv = {
                "ansible_connection": "local",
                "host_agents_local_docs": docs,
                "host_agents_service_address_pin_hosts_file": str(f),
                "host_agents_service_address_pin_owner": user,
                "host_agents_service_address_pin_group": group,
            }
            if h in self.raw:  # CentOS 6/7 raw path (inventory override), same local connection
                hv["raw_provisioning_path"] = True
            declared = pins.get(h) if pins else self.pins[h]
            if declared is not None:
                hv["host_agents_service_address_pins"] = declared
            hosts[h] = hv
            if h in self.backup_only:
                backup[h] = {}
        inv = {
            "all": {
                "children": {
                    "servers": {"hosts": hosts},
                    "host_agents_backup_only": {"hosts": backup},
                    "host_agents_excluded": {"hosts": {}},
                }
            }
        }
        (self.tmp / "inv.yml").write_text(yaml.safe_dump(inv))
        cmd = ["ansible-playbook", "-i", str(self.tmp / "inv.yml"), str(ENTRY), "-e", "target_hosts=servers"]
        # 설치·설정(otel) 단계는 이 머신에 깔지 않게 끈다: 핀과 앞 단계(프로브·입력 해석)만 본다.
        cmd += [
            "-e",
            "ansible_become=false",
            "-e",
            "enable_otelcol=false",
            "-e",
            "enable_backup=false",
            "-e",
            "enable_raid_status=false",
            "-e",
            "enable_time_sync=false",
            *args,
        ]
        if tags:
            cmd += ["--tags", tags]
        env = dict(os.environ, CURL_CA_BUNDLE=str(self.ca), ANSIBLE_NOCOLOR="1")
        fake = self.tmp / "fakebin"
        if self.raw:  # every host of a raw run is a CentOS 7 box: the OS probe's cat answers for it
            fake.mkdir(exist_ok=True)
            (fake / "cat").write_text(
                '#!/bin/sh\ncase "$1" in\n /etc/os-release) exit 1;;\n'
                ' /etc/redhat-release) echo "CentOS Linux release 7.9.2009 (Core)";;\n *) exec /usr/bin/cat "$@";;\nesac\n'
            )
            (fake / "cat").chmod(0o755)
        if fake.exists():
            env["PATH"] = f"{fake}:{env['PATH']}"
        return subprocess.run(
            cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=ROOT_DIR, timeout=300, env=env
        )

    def block(self, host):
        text = self.files[host].read_text()
        m = re.search(rf"{re.escape(BEGIN)}\n(.*?){re.escape(END)}\n", text, re.S)
        return (m.group(1), text.replace(m.group(0), "")) if m else (None, text)


@pytest.fixture
def env(tmp_path, responder):
    return Env(tmp_path, responder)


def changed_counts(res):
    recap = res.stdout.split("PLAY RECAP", 1)[1]
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"^(\S+)\s*:.*?changed=(\d+)", recap, re.M)}


def snapshot(path):
    st = path.stat()
    return path.read_text(), st.st_mode, st.st_mtime_ns


PIN_O2 = [{"name": O2, "address": "127.0.0.1"}]


@pytest.mark.spec("PIN-012")
def test_a_declared_pin_writes_one_marked_block_and_leaves_other_lines_and_sets_0644(env):
    env.host("host-a", PIN_O2)
    res = env.run()
    assert res.returncode == 0, res.stdout + res.stderr
    block, rest = env.block("host-a")
    assert block == f"127.0.0.1 {O2}\n" and rest == BASE_LINES
    assert env.files["host-a"].stat().st_mode & 0o777 == 0o644


@pytest.mark.spec("PIN-014")
def test_without_a_declaration_the_hosts_file_is_not_touched(env):
    env.host("host-a")
    before = snapshot(env.files["host-a"])
    res = env.run()
    assert res.returncode == 0, res.stdout + res.stderr
    assert snapshot(env.files["host-a"]) == before


@pytest.mark.spec("PIN-013")
@pytest.mark.spec("PIN-015")
def test_create_change_delete_and_a_second_run_changes_nothing(env):
    env.host("host-a", PIN_O2)
    assert env.run().returncode == 0
    again = env.run()
    assert again.returncode == 0 and changed_counts(again)["host-a"] == 0, again.stdout
    # 선언 변경(Service 이름 하나 추가)
    both = [{"name": O2, "address": "127.0.0.1"}, {"name": S3, "address": "127.0.0.1"}]
    first = env.run(pins={"host-a": both})
    assert first.returncode == 0 and changed_counts(first)["host-a"] == 1, first.stdout
    assert env.block("host-a")[0] == f"127.0.0.1 {O2}\n127.0.0.1 {S3}\n"
    # 삭제: 선언을 비우면 블록이 사라지고 나머지는 그대로다
    gone = env.run(pins={"host-a": []})
    assert gone.returncode == 0, gone.stdout + gone.stderr
    assert env.block("host-a") == (None, BASE_LINES)
    again = env.run(pins={"host-a": []})
    assert changed_counts(again)["host-a"] == 0


@pytest.mark.spec("PIN-010")
@pytest.mark.parametrize(
    "pins",
    [
        [{"name": "evil.example.test", "address": "127.0.0.1"}],
        [{"name": O2, "address": "not-an-ip"}],
    ],
)
def test_an_unknown_name_or_non_ip_address_is_refused_before_the_host_changes(env, pins):
    env.host("host-a", pins)
    before = snapshot(env.files["host-a"])
    res = env.run()
    assert res.returncode != 0 and "Service Address Pin" in res.stdout
    assert snapshot(env.files["host-a"]) == before


@pytest.mark.spec("PIN-011")
def test_an_unreachable_pin_fails_only_that_host_and_writes_no_block_even_under_check(env):
    env.host("host-a", PIN_O2)
    env.host("host-b", PIN_O2, backup_only=True)
    env.host("host-bad", [{"name": O2, "address": "127.0.0.2"}])  # 127.0.0.2에는 응답자가 없다: 연결 거부
    before = snapshot(env.files["host-bad"])
    res = env.run()
    assert res.returncode != 0
    assert env.block("host-a")[0] == f"127.0.0.1 {O2}\n" and env.block("host-b")[0] == f"127.0.0.1 {O2}\n"
    assert snapshot(env.files["host-bad"]) == before
    assert re.search(r"host-bad\s*:.*failed=1", res.stdout)
    # 미리 보기에서도 도달 실패가 드러나고, 아무것도 쓰지 않는다
    env.files["host-a"].write_text(BASE_LINES)
    checked = env.run("--check", "--diff")
    assert checked.returncode != 0 and re.search(r"host-bad\s*:.*failed=1", checked.stdout)
    assert snapshot(env.files["host-bad"]) == before


@pytest.mark.spec("PIN-016")
def test_check_diff_shows_only_the_block_and_writes_nothing(env):
    env.host("host-a", PIN_O2)
    before = snapshot(env.files["host-a"])
    res = env.run("--check", "--diff")
    assert res.returncode == 0, res.stdout + res.stderr
    assert snapshot(env.files["host-a"]) == before
    assert f"+127.0.0.1 {O2}" in res.stdout and f"+{BEGIN}" in res.stdout
    assert "localhost" not in "".join(line for line in res.stdout.splitlines() if line.startswith(("+", "-")))


@pytest.mark.spec("PIN-017")
@pytest.mark.parametrize("tags", ["agents_install", "agents_config", "backup"])
def test_the_pin_runs_under_each_agents_tag_and_for_backup_only_hosts(env, tags):
    env.host("host-a", PIN_O2)
    env.host("host-b", PIN_O2, backup_only=True)
    res = env.run(tags=tags)
    assert res.returncode == 0, res.stdout + res.stderr
    assert env.block("host-a")[0] == f"127.0.0.1 {O2}\n"
    assert env.block("host-b")[0] == f"127.0.0.1 {O2}\n"


@pytest.mark.spec("PIN-018")
def test_the_pin_is_not_applied_by_an_unrelated_tag(env):
    env.host("host-a", PIN_O2)
    before = snapshot(env.files["host-a"])
    res = env.run(tags="raid")
    assert res.returncode == 0, res.stdout + res.stderr
    assert snapshot(env.files["host-a"]) == before


def fake_curl(env, rc=0):
    """curl on PATH that logs its arguments, then runs the real curl (rc=0) or fails like a refused connection."""
    b = env.tmp / "fakebin"
    b.mkdir(exist_ok=True)
    real = subprocess.run(["which", "curl"], capture_output=True, text=True).stdout.strip()
    body = f'exec {real} "$@"' if rc == 0 else f"exit {rc}"
    (b / "curl").write_text(f'#!/bin/sh\necho "$@" >> {env.tmp}/curl.log\n{body}\n')
    (b / "curl").chmod(0o755)
    return env.tmp / "curl.log"


@pytest.mark.spec("PIN-030")
@pytest.mark.spec("PIN-021")
@pytest.mark.spec("PIN-022")
def test_raw_path_writes_the_same_block_as_modern_changes_and_deletes_it_and_a_second_run_changes_nothing(env):
    env.host("host-raw", PIN_O2, raw=True)
    log = fake_curl(env)
    res = env.run()
    assert res.returncode == 0, res.stdout + res.stderr
    assert env.block("host-raw") == (f"127.0.0.1 {O2}\n", BASE_LINES)  # the modern tests assert this same block
    assert env.files["host-raw"].stat().st_mode & 0o777 == 0o644
    assert "--resolve" in log.read_text()  # the host's own curl did the reach check
    again = env.run()
    assert again.returncode == 0 and changed_counts(again)["host-raw"] == 0, again.stdout
    both = [{"name": O2, "address": "127.0.0.1"}, {"name": S3, "address": "127.0.0.1"}]
    first = env.run(pins={"host-raw": both})
    assert changed_counts(first)["host-raw"] == 1 and env.block("host-raw")[0] == f"127.0.0.1 {O2}\n127.0.0.1 {S3}\n"
    assert env.run(pins={"host-raw": []}).returncode == 0
    assert env.block("host-raw") == (None, BASE_LINES)
    assert changed_counts(env.run(pins={"host-raw": []}))["host-raw"] == 0


@pytest.mark.spec("PIN-031")
def test_raw_path_without_a_declaration_does_not_touch_the_hosts_file(env):
    env.host("host-raw", raw=True)
    before = snapshot(env.files["host-raw"])
    assert env.run().returncode == 0
    assert snapshot(env.files["host-raw"]) == before


@pytest.mark.spec("PIN-032")
@pytest.mark.spec("PIN-020")
def test_raw_path_unreachable_pin_fails_only_that_host_and_writes_nothing_even_under_check(env):
    env.host("host-raw", PIN_O2, raw=True)
    env.host("host-z-bad", [{"name": O2, "address": "127.0.0.2"}], raw=True)  # nothing listens on 127.0.0.2
    before = snapshot(env.files["host-z-bad"])
    res = env.run()
    assert res.returncode != 0 and re.search(r"host-z-bad\s*:.*failed=1", res.stdout)
    assert env.block("host-raw")[0] == f"127.0.0.1 {O2}\n" and snapshot(env.files["host-z-bad"]) == before
    env.files["host-raw"].write_text(BASE_LINES)
    checked = env.run("--check", "--diff")
    assert re.search(r"host-z-bad\s*:.*failed=1", checked.stdout) and snapshot(env.files["host-z-bad"]) == before


@pytest.mark.spec("PIN-033")
def test_raw_path_fails_a_host_whose_curl_cannot_connect_and_writes_nothing(env):
    env.host("host-raw", PIN_O2, raw=True)
    before = snapshot(env.files["host-raw"])
    fake_curl(env, rc=7)
    res = env.run()
    assert res.returncode != 0 and snapshot(env.files["host-raw"]) == before


@pytest.mark.spec("PIN-034")
def test_raw_path_check_diff_shows_the_block_and_writes_nothing(env):
    env.host("host-raw", PIN_O2, raw=True)
    before = snapshot(env.files["host-raw"])
    res = env.run("--check", "--diff")
    assert res.returncode == 0, res.stdout + res.stderr
    assert snapshot(env.files["host-raw"]) == before
    assert f"+127.0.0.1 {O2}" in res.stdout and BEGIN in res.stdout
