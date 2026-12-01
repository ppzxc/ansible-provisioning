"""리다이렉트 응답에 토큰·AppRole 본문이 재전송되지 않는다(최종 리뷰 5차 3번). 공용 모듈 `_bao_http`와 이를 쓰는 모든 호출처를 본다."""

import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from ansible_collections.ppzxc.provisioning.plugins.module_utils import openbao_http as _bao_http
from ansible_collections.ppzxc.provisioning.plugins.module_utils import openbao_reader as _openbao_reader


class _Server:
    def __init__(self, handler):
        self.srv = HTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def redirect_pair():
    """A 서버는 307로 B 서버를 가리킨다. B가 받은 요청(헤더·본문)을 기록한다."""
    seen = []

    class Target(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _rec(self):
            seen.append(
                {
                    "path": self.path,
                    "token": self.headers.get("X-Vault-Token"),
                    "headers": dict(self.headers.items()),
                    "body": self.rfile.read(int(self.headers.get("Content-Length", 0))).decode(),
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        do_GET = do_POST = _rec

    b = _Server(Target)

    class Source(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _redir(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(307)
            self.send_header("Location", b.url + self.path)
            self.end_headers()

        do_GET = do_POST = _redir

    a = _Server(Source)
    yield a, seen
    a.close()
    b.close()


@pytest.mark.spec("BAO-004")
def test_the_shared_opener_does_not_follow_a_redirect_so_nothing_is_forwarded(redirect_pair):
    a, seen = redirect_pair
    req = urllib.request.Request(a.url + "/v1/x", headers={"X-Vault-Token": "secret-token"})
    with pytest.raises(urllib.error.HTTPError) as err:
        _bao_http.urlopen(req, timeout=5)
    assert err.value.code == 307 and seen == []


@pytest.mark.spec("BAO-004")
def test_the_reader_login_and_reads_never_forward_the_token_or_the_approle_body(redirect_pair):
    a, seen = redirect_pair
    reader = _openbao_reader.Reader({"vault_addr": a.url, "vault_role_id": "role-xyz", "vault_secret_id": "secret-xyz"})
    with pytest.raises(_openbao_reader.OpenBaoError, match="307"):
        reader.read("inventory/assets/host-a")  # 로그인(POST 본문에 secret_id)이 먼저 307을 만난다
    with pytest.raises(_openbao_reader.OpenBaoError, match="307"):
        _openbao_reader.Reader({"vault_addr": a.url, "_vault_token": "tok-xyz"}).read("inventory/assets/host-a")
    assert seen == []


@pytest.mark.spec("BAO-004")
def test_a_redirect_tells_the_operator_to_point_vault_addr_at_the_active_node(redirect_pair):
    a, _ = redirect_pair
    with pytest.raises(_openbao_reader.OpenBaoError, match="활성 노드"):
        _openbao_reader.Reader({"vault_addr": a.url, "_vault_token": "t"}).read("inventory/assets/host-a")


@pytest.mark.spec("BAO-004")
def test_no_module_of_the_collection_uses_the_following_urlopen():
    for path in (ROOT / "collections/ansible_collections/ppzxc/provisioning/plugins").rglob("*.py"):
        if path.name == "openbao_http.py":  # 공용 열기 자신(설명 글에만 이름이 나온다)
            continue
        assert "urllib.request.urlopen" not in path.read_text(encoding="utf-8"), path
