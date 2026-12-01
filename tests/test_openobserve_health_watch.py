"""OpenObserve 생존 타이머 (MON-219~226).

1. 확인 스크립트(`roles/monitoring/files/openobserve-health-check.sh`)를 실제 bash로, 가짜 OpenObserve 헬스
   엔드포인트와 가짜 webhook 서버를 상대로 실행한다: 관찰하는 것은 webhook으로 간 요청과 종료코드뿐이다.
2. 배포 태스크(`o2_health_watch.yml`)를 localhost에서 실제 ansible-playbook으로 실행한다:
   검사하는 쪽 호스트에만 배포되고, 시크릿 env 파일 권한이 0600이다.
"""

import getpass
import grp
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml
from _helpers import ROLES, ROOT_DIR

ROLE = ROLES / "monitoring"
SCRIPT = ROLE / "files" / "openobserve-health-check.sh"
TASKS = ROLE / "tasks" / "o2_health_watch.yml"
WEBHOOK_URL_PATH = "/hook/SECRET-WEBHOOK-PATH"


class Server:
    """status가 바뀌는 HTTP 서버. 받은 요청을 기록한다."""

    def __init__(self, status=200):
        self.status = status
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode() if length else ""
                outer.requests.append(
                    {"method": self.command, "path": self.path, "body": body, "headers": dict(self.headers)}
                )
                self.send_response(outer.status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            do_GET = do_POST = _handle

            def log_message(self, *args):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def world(tmp_path):
    o2, hook = Server(200), Server(200)
    state = tmp_path / "state"
    state.mkdir()
    env_file = tmp_path / "env"
    env_file.write_text(
        f"O2_HEALTH_URL='{o2.url}/healthz'\n"
        f"O2_WEBHOOK_URL='{hook.url}{WEBHOOK_URL_PATH}'\n"
        "O2_WEBHOOK_AUTH_HEADER='X-Alert-Auth'\nO2_WEBHOOK_TOKEN='tok-123'\n"
        f"O2_HEALTH_STATE_DIR='{state}'\nO2_HEALTH_RENOTIFY_MINUTES='60'\n"
    )
    yield type("World", (), {"o2": o2, "hook": hook, "state": state, "env_file": env_file})
    o2.close()
    hook.close()


def run_check(world, **extra_env):
    env = {**os.environ, "O2_HEALTH_ENV_FILE": str(world.env_file), **extra_env}
    return subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=60
    )


def posts(world):
    return [r for r in world.hook.requests if r["method"] == "POST"]


@pytest.mark.spec("MON-222")
def test_healthy_openobserve_sends_nothing(world):
    res = run_check(world)
    assert res.returncode == 0 and posts(world) == []
    assert [r["path"] for r in world.o2.requests] == ["/healthz"]


@pytest.mark.spec("MON-222")
def test_failing_health_sends_one_p1_notification_to_the_webhook(world):
    world.o2.status = 503
    res = run_check(world)
    assert res.returncode == 0, res.stderr
    (req,) = posts(world)
    assert req["path"] == WEBHOOK_URL_PATH
    assert req["headers"]["X-Alert-Auth"] == "tok-123"
    assert req["headers"]["Content-Type"].startswith("text/plain")
    text = req["body"]
    assert not text.lstrip().startswith("{") and "\\n" not in text and "\n■ 조치" in text
    assert "[P1 긴급]" in text and "OpenObserve" in text


@pytest.mark.spec("MON-222")
def test_query_string_of_the_health_url_is_not_put_in_the_alert_body(world):
    run_check(world, O2_HEALTH_URL_OVERRIDE="http://127.0.0.1:1/healthz?token=SECRET-QUERY")
    (req,) = posts(world)
    assert "SECRET-QUERY" not in req["body"] and "■ 대상: http://127.0.0.1:1/healthz\n" in req["body"]


@pytest.mark.spec("MON-222")
def test_a_body_over_the_old_json_limit_is_delivered_whole(world):
    """JSON 경로는 본문 2000자를 넘으면 거부했다. text/plain 경로는 그대로 전달한다."""
    long_target = "http://127.0.0.1:1/" + "x" * 3000
    run_check(world, O2_HEALTH_URL_OVERRIDE=long_target)
    (req,) = posts(world)
    assert len(req["body"]) > 2000
    assert req["body"].rstrip().endswith("#openobserve-health")


@pytest.mark.spec("MON-222")
def test_unreachable_openobserve_is_also_a_failure(world):
    run_check(world, O2_HEALTH_URL_OVERRIDE="http://127.0.0.1:1/healthz")
    assert len(posts(world)) == 1


@pytest.mark.spec("MON-222")
def test_same_outage_is_renotified_only_after_60_minutes(world):
    world.o2.status = 503
    run_check(world)
    run_check(world)
    assert len(posts(world)) == 1
    marker = next(world.state.iterdir())
    old = time.time() - 61 * 60
    os.utime(marker, (old, old))
    run_check(world)
    assert len(posts(world)) == 2
    run_check(world)
    assert len(posts(world)) == 2


@pytest.mark.spec("MON-222")
def test_recovery_sends_nothing_and_a_new_outage_notifies_immediately(world):
    world.o2.status = 503
    run_check(world)
    world.o2.status = 200
    run_check(world)
    assert len(posts(world)) == 1 and list(world.state.iterdir()) == []
    world.o2.status = 503
    run_check(world)
    assert len(posts(world)) == 2


@pytest.mark.spec("MON-222")
def test_failed_webhook_delivery_fails_the_run_and_is_retried_next_time(world):
    world.o2.status = 503
    world.hook.status = 500
    assert run_check(world).returncode != 0
    world.hook.status = 200
    assert run_check(world).returncode == 0
    assert len(posts(world)) == 2


@pytest.mark.spec("MON-222")
def test_manual_verification_override_points_the_check_at_a_wrong_url(world):
    """런북의 수동 검증: 대상 URL을 틀린 값으로 한 번 실행하면 통지가 도착한다."""
    run_check(world, O2_HEALTH_URL_OVERRIDE="http://127.0.0.1:1/healthz")
    assert len(posts(world)) == 1
    assert world.o2.requests == []


def _rewrite_env(world, drop=(), add=""):
    lines = [l for l in world.env_file.read_text().splitlines() if not l.startswith(tuple(k + "=" for k in drop))]
    world.env_file.write_text("\n".join(lines) + "\n" + add)


@pytest.mark.spec("MON-222")
def test_token_without_a_header_name_is_refused_instead_of_guessing_a_name(world):
    _rewrite_env(world, drop=("O2_WEBHOOK_AUTH_HEADER",))
    world.o2.status = 503
    res = run_check(world)
    assert res.returncode != 0 and posts(world) == []
    assert "tok-123" not in res.stdout + res.stderr


@pytest.mark.spec("MON-222")
def test_no_token_means_no_auth_header(world):
    _rewrite_env(world, drop=("O2_WEBHOOK_AUTH_HEADER", "O2_WEBHOOK_TOKEN"))
    world.o2.status = 503
    assert run_check(world).returncode == 0
    (req,) = posts(world)
    assert not {"X-Alert-Auth", "Authorization"} & set(req["headers"])


@pytest.mark.spec("MON-222")
def test_webhook_secret_is_not_printed(world):
    world.o2.status = 503
    res = run_check(world)
    out = res.stdout + res.stderr
    assert "SECRET-WEBHOOK-PATH" not in out and "tok-123" not in out


@pytest.mark.parametrize("missing", ["O2_HEALTH_URL", "O2_WEBHOOK_URL"])
@pytest.mark.spec("MON-222")
def test_missing_config_fails_the_unit_and_names_the_missing_setting(world, missing):
    lines = [l for l in world.env_file.read_text().splitlines() if not l.startswith(missing + "=")]
    world.env_file.write_text("\n".join(lines) + "\n")
    res = run_check(world)
    other = ({"O2_HEALTH_URL", "O2_WEBHOOK_URL"} - {missing}).pop()
    assert res.returncode != 0 and missing in res.stderr and other not in res.stderr
    assert posts(world) == []


# --- 배포 태스크 -------------------------------------------------------------------------------


def _deploy(tmp_path, is_checker, os_path="modern", expect_ok=True, notify=None, extra=None):
    t = tmp_path
    vars_ = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text())
    vars_.update(yaml.safe_load((ROLE / "vars" / "main.yml").read_text()))
    vars_.update(
        {
            "role_path": str(ROLE),
            "host_agents_os_path": os_path,
            "ansible_service_mgr": "sysv",
            "host_agents_o2_health_checker": "localhost" if is_checker else "host-chk",
            "o2_endpoint": "https://o2.example:5080",
            "o2_ca_file": "",
            "openbao_fixture": {"secrets/services/alert/notify": notify or {"url": "https://hook.example/SECRET"}},
            "o2_health_script_path": str(t / "sbin" / "check.sh"),
            "o2_health_config_dir": str(t / "etc"),
            "o2_health_state_dir": str(t / "var"),
            "otelcol_systemd_unit_dir": str(t / "units"),
            "host_agents_owner": getpass.getuser(),
            "host_agents_group": grp.getgrgid(os.getgid()).gr_name,
            **(extra or {}),
        }
    )
    (t / "sbin").mkdir()
    (t / "units").mkdir()
    (t / "vars.yml").write_text(yaml.safe_dump(vars_))
    pb = t / "deploy.yml"
    pb.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "become": False,
                    "vars_files": [str(t / "vars.yml")],
                    "tasks": [{"ansible.builtin.import_tasks": str(TASKS)}],
                }
            ]
        )
    )
    res = subprocess.run(
        ["ansible-playbook", "-i", "localhost,", str(pb)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ROOT_DIR,
        timeout=120,
    )
    if expect_ok:
        assert res.returncode == 0, res.stdout + res.stderr
    return res


def mode(p):
    return oct(p.stat().st_mode & 0o7777)


@pytest.mark.spec("MON-224")
@pytest.mark.spec("MON-223")
def test_checker_host_gets_script_secret_env_and_five_minute_timer(tmp_path):
    res = _deploy(tmp_path, True)
    assert mode(tmp_path / "sbin" / "check.sh") == "0o755"
    env = tmp_path / "etc" / "env"
    assert mode(env) == "0o600" and "https://hook.example/SECRET" in env.read_text()
    assert "https://o2.example:5080/healthz" in env.read_text()
    assert mode(tmp_path / "etc") == "0o700"
    timer = (tmp_path / "units" / "openobserve-health.timer").read_text()
    assert "OnUnitActiveSec=5min" in timer and "WantedBy=timers.target" in timer
    service = (tmp_path / "units" / "openobserve-health.service").read_text()
    assert "Type=oneshot" in service and str(tmp_path / "sbin" / "check.sh") in service
    assert "SECRET" not in res.stdout + res.stderr


@pytest.mark.spec("MON-223")
def test_env_file_carries_token_and_header_name_only_when_the_notify_document_has_a_token(tmp_path):
    secret = "ALERT-TOKEN-FAKE-9"
    notify = {"url": "https://hook.example/SECRET", "token": secret}
    (tmp_path / "named").mkdir()
    res = _deploy(tmp_path / "named", True, notify={**notify, "auth_header": "X-Alert-Auth"})
    env = (tmp_path / "named" / "etc" / "env").read_text()
    assert f"O2_WEBHOOK_TOKEN='{secret}'" in env or f"O2_WEBHOOK_TOKEN={secret}" in env
    assert "O2_WEBHOOK_AUTH_HEADER=X-Alert-Auth" in env and mode(tmp_path / "named" / "etc" / "env") == "0o600"
    assert secret not in res.stdout + res.stderr
    # 인벤토리 변수로도 넣을 수 있고, OpenBao 문서의 auth_header가 있으면 그것이 우선한다.
    (tmp_path / "inv").mkdir()
    _deploy(tmp_path / "inv", True, notify=notify, extra={"o2_health_auth_header": "X-Inventory-Auth"})
    assert "O2_WEBHOOK_AUTH_HEADER=X-Inventory-Auth" in (tmp_path / "inv" / "etc" / "env").read_text()
    (tmp_path / "both").mkdir()
    _deploy(
        tmp_path / "both",
        True,
        notify={**notify, "auth_header": "X-Alert-Auth"},
        extra={"o2_health_auth_header": "X-Inventory-Auth"},
    )
    assert "O2_WEBHOOK_AUTH_HEADER=X-Alert-Auth" in (tmp_path / "both" / "etc" / "env").read_text()
    (tmp_path / "without").mkdir()
    _deploy(tmp_path / "without", True)
    assert "O2_WEBHOOK_TOKEN" not in (tmp_path / "without" / "etc" / "env").read_text()


@pytest.mark.spec("MON-220")
def test_a_token_without_any_header_name_fails_the_deploy_before_any_change(tmp_path):
    res = _deploy(tmp_path, True, expect_ok=False, notify={"url": "https://hook.example/SECRET", "token": "tok-x"})
    assert res.returncode != 0 and not (tmp_path / "etc" / "env").exists()
    assert "tok-x" not in res.stdout + res.stderr


@pytest.mark.spec("MON-220")
def test_a_malformed_auth_header_name_fails_the_deploy_before_any_change(tmp_path):
    res = _deploy(
        tmp_path,
        True,
        expect_ok=False,
        notify={"url": "https://hook.example/SECRET", "token": "t", "auth_header": 'X"\nurl = "http://evil'},
    )
    assert res.returncode != 0 and not (tmp_path / "etc" / "env").exists()
    assert "http://evil" not in res.stdout + res.stderr


@pytest.mark.spec("MON-221")
def test_other_hosts_get_nothing(tmp_path):
    _deploy(tmp_path, False)
    assert list((tmp_path / "sbin").iterdir()) == [] and list((tmp_path / "units").iterdir()) == []
    assert not (tmp_path / "etc").exists()


@pytest.mark.spec("MON-219")
def test_checker_host_on_a_non_modern_path_fails_loudly_instead_of_silently_skipping(tmp_path):
    res = _deploy(tmp_path, True, os_path="legacy_el7", expect_ok=False)
    assert res.returncode != 0 and "OpenObserve 생존 타이머" in res.stdout + res.stderr
    assert list((tmp_path / "units").iterdir()) == []


@pytest.mark.spec("MON-221")
def test_non_checker_host_on_a_non_modern_path_is_not_an_error(tmp_path):
    _deploy(tmp_path, False, os_path="legacy_el7")


def test_no_checker_host_is_declared_by_default_so_no_host_gets_the_timer_or_tcp_check():
    d = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text())
    assert d["host_agents_o2_health_checker"] == ""


@pytest.mark.spec("MON-220")
def test_deploy_fails_before_any_change_when_the_alert_notify_document_is_missing(tmp_path):
    """secrets/services/alert/notify 문서가 없으면 다른 값으로 대체하지 않고 배포 전에 실패한다."""
    t = tmp_path
    vars_ = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text())
    vars_.update(yaml.safe_load((ROLE / "vars" / "main.yml").read_text()))
    vars_.update(
        {
            "role_path": str(ROLE),
            "host_agents_os_path": "modern",
            "ansible_service_mgr": "sysv",
            "host_agents_o2_health_checker": "localhost",
            "o2_endpoint": "https://o2.example:5080",
            "o2_ca_file": "",
            "openbao_fixture": {"inventory/services/openobserve": {"url": "https://o2.example:5080"}},
        }
    )
    (t / "vars.yml").write_text(yaml.safe_dump(vars_))
    pb = t / "deploy.yml"
    pb.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars_files": [str(t / "vars.yml")],
                    "tasks": [{"ansible.builtin.import_tasks": str(TASKS)}],
                }
            ]
        )
    )
    res = subprocess.run(
        ["ansible-playbook", "-i", "localhost,", str(pb)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        cwd=ROOT_DIR,
        timeout=120,
    )
    assert res.returncode != 0 and "secrets/services/alert/notify" in res.stdout + res.stderr


def _task(prefix):
    def flat(items):
        for t in items:
            yield t
            yield from flat(t.get("block", []))

    return next(t for t in flat(yaml.safe_load(TASKS.read_text())) if t.get("name", "").startswith(prefix))


@pytest.mark.spec("MON-225")
def test_systemd_is_reloaded_only_on_systemd_hosts_and_only_when_a_unit_changed():
    when = _task("[MON-225]")["when"]
    assert 'ansible_service_mgr == "systemd"' in when and "_o2_health_units is changed" in when


@pytest.mark.spec("MON-226")
def test_the_timer_is_started_and_enabled_on_systemd_hosts_without_probing_in_check_mode_after_a_change():
    task = _task("[MON-226]")
    assert task["ansible.builtin.systemd"] == {"name": "openobserve-health.timer", "state": "started", "enabled": True}
    assert 'ansible_service_mgr == "systemd"' in task["when"]
    assert "not ansible_check_mode or not (_o2_health_units is changed)" in task["when"]
