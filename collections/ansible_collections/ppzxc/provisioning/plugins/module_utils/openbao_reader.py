"""공용 OpenBao 읽기 지점의 구현(infra-automation lookup_plugins/_openbao_reader.py를 옮겼다).

lookup ``openbao_doc``과 접속 해석 lookup이 이 모듈 하나를 쓴다(로그인 캐시 ``_LOGIN_CACHE``·표시 수준이 갈라지지 않는다).

* 네임스페이스는 ``infra``, 마운트는 ``inventory``·``secrets`` 둘뿐이다. 이를 바꾸는 변수·환경 변수는 없다.
* 문서가 없으면(404) 실패한다. ``required=False``만 ``{}``를 받는다. 403·연결 오류는 항상 실패한다.
* 인증은 AppRole뿐이다. 변수 ``_vault_token``(플레이 첫머리에서 ``@token``으로 한 번 받은 토큰)이 있으면 그것을 쓰고,
  없으면 ``vault_role_id``/``vault_secret_id``(또는 환경 변수 ``VAULT_ROLE_ID``/``VAULT_SECRET_ID``)로 로그인한다.
  평문 토큰(``VAULT_TOKEN``·``vault_token``) 경로는 없다. 주소는 ``vault_addr``/``VAULT_ADDR``.
* https는 인증서를 검증한다. 끄려면 ``vault_validate_certs: false``(또는 ``VAULT_SKIP_VERIFY=true``), 사설 CA는
  ``vault_cacert``/``VAULT_CACERT``로 준다.
* 로그인은 프로세스 안에서만 캐시하고 TTL(30분)에서 여유(5분)를 뺀 시간이 지나면 버린다. 받아 둔 ``_vault_token``이
  만료돼 403이면 AppRole로 한 번 다시 로그인해 같은 읽기를 되풀이한다(정책 거부는 같은 403으로 끝난다).
* ``openbao_fixture``(키 ``<마운트>/<문서 경로>``, 값 문서)가 정의돼 있으면 네트워크 없이 그 안에서만 답한다.
* 오류 메시지에는 문서 경로와 상태 코드만 넣는다(응답 본문은 비밀일 수 있다). 이 메시지는 ``no_log`` 태스크에서도
  운영자가 403과 연결 오류를 구분하도록 표시 채널(Display.error)로도 낸다. ``quiet``면 -vv로 낮춘다.
* 한 Reader가 읽은 문서는 그 Reader 안에서 다시 읽지 않는다.
"""

from __future__ import annotations

import copy
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

from ansible.errors import AnsibleError
from ansible.utils.display import Display
from ansible_collections.ppzxc.provisioning.plugins.module_utils import openbao_http

NAMESPACE = "infra"
MOUNTS = ("inventory", "secrets")
DEFAULT_ADDR = "http://openbao:8200"
TIMEOUT = 5
LOGIN_TTL = 1800  # AppRole 로그인 토큰 TTL(30분)
LOGIN_MARGIN = 300  # 캐시 토큰은 TTL에서 이 여유를 뺀 시간이 지나면 버리고 다시 로그인한다

_LOGIN_CACHE: dict[tuple[str, str, str], tuple[str, float]] = {}  # (주소, role, secret) -> (토큰, 로그인 시각)

display = Display()
_state = {"quiet": False}  # errors='ignore'·'warn' 호출자는 quiet=true로 표시 수준을 낮춘다


def _now() -> float:
    return time.monotonic()


def _cached_token(key: tuple[str, str, str]) -> str | None:
    entry = _LOGIN_CACHE.get(key)
    if entry is None:
        return None
    token, at = entry
    if _now() - at >= LOGIN_TTL - LOGIN_MARGIN:
        _LOGIN_CACHE.pop(key, None)
        return None
    return token


class OpenBaoError(AnsibleError):  # type: ignore[misc]
    status: int | None = None  # HTTP 상태(없으면 None)
    shown: bool = False  # 표시 채널로 이미 냈는가


def set_quiet(flag: bool) -> None:
    _state["quiet"] = bool(flag)


def _emit(msg: str) -> None:
    if _state["quiet"]:
        display.vv(msg)
    else:
        display.error(msg)


def _fail(msg: str, status: int | None = None, show: bool = True) -> OpenBaoError:
    """OpenBaoError를 만든다. ``show``면 같은 메시지를 표시 채널로도 낸다(no_log가 사유를 가리므로)."""
    exc = OpenBaoError(msg)
    exc.status = status
    if show:
        _emit(msg)
        exc.shown = True
    return exc


class _NotFound(Exception):
    pass


def _first(variables: Mapping[str, Any], names: list[str], env_names: tuple[str, ...] = ()) -> str:
    for n in names:
        v = variables.get(n)
        if v not in (None, ""):
            return str(v)
    for n in env_names:
        v = os.environ.get(n)
        if v:
            return v
    return ""


class Reader:
    """한 번의 lookup 호출이 쓰는 읽기 객체. ``variables``는 lookup이 받은 호스트 변수다."""

    def __init__(self, variables: Mapping[str, Any], templar: Any = None) -> None:
        self.variables = variables
        fixture = variables.get("openbao_fixture")
        if isinstance(fixture, str) and templar is not None:
            fixture = templar.template(fixture)
        self.fixture: dict[str, Any] | None = fixture if isinstance(fixture, dict) else None
        self.addr = (_first(variables, ["vault_addr"], ("VAULT_ADDR",)) or DEFAULT_ADDR).rstrip("/")
        validate = variables.get("vault_validate_certs")
        if validate in (None, ""):
            validate = "false" if os.environ.get("VAULT_SKIP_VERIFY", "").lower() in ("true", "1", "yes") else "true"
        self.verify = str(validate).lower() in ("true", "1", "yes")
        self.cacert = _first(variables, ["vault_cacert"], ("VAULT_CACERT",))
        self._memo: dict[str, Any] = {}  # 이 Reader가 읽은 문서(같은 태스크 안의 중복 읽기 방지)
        self._token_origin = ""  # shared(_vault_token)·cache(프로세스 캐시)·login(방금 로그인)
        self._renewed = ""  # 403 뒤 다시 로그인해 얻은 토큰
        self._ctx: ssl.SSLContext | None = None
        self._ctx_ready = False

    # --- 인증 --------------------------------------------------------------
    def _approle(self) -> tuple[str, str]:
        v = self.variables
        return _first(v, ["vault_role_id"], ("VAULT_ROLE_ID",)), _first(v, ["vault_secret_id"], ("VAULT_SECRET_ID",))

    def token(self) -> str:
        if self.fixture is not None:
            return ""
        if self._renewed:
            return self._renewed
        role, secret = self._approle()
        cached = _cached_token((self.addr, role, secret)) if (role and secret) else None
        if cached:
            # 이 프로세스가 로그인해 둔 토큰은 `_vault_token`보다 항상 새롭다: 만료된 공유 토큰의 403 → 재로그인을 되풀이하지 않는다.
            self._token_origin = "cache"
            return cached
        shared = _first(self.variables, ["_vault_token"])
        if shared:
            self._token_origin = "shared"  # 만료됐을 수 있다
            return shared
        if role and secret:
            self._token_origin = "login"
            return self._login(role, secret)
        raise _fail("OpenBao 인증 정보가 없습니다(AppRole: VAULT_ROLE_ID와 VAULT_SECRET_ID)")

    def _renew(self) -> str | None:
        """공유 토큰이 403이면 AppRole로 새로 로그인한 토큰. 다시 로그인할 수 없으면 None(정책 거부는 되풀이하지 않는다)."""
        role, secret = self._approle()
        if self._token_origin != "shared" or not (role and secret):
            return None
        _LOGIN_CACHE.pop((self.addr, role, secret), None)
        self._renewed = self._login(role, secret)
        self._token_origin = "login"
        return self._renewed

    def _login(self, role: str, secret: str) -> str:
        key = (self.addr, role, secret)
        if _cached_token(key) is None:
            body = json.dumps({"role_id": role, "secret_id": secret}).encode()
            req = urllib.request.Request(
                self.addr + "/v1/auth/approle/login",
                data=body,
                method="POST",
                headers={"X-Vault-Namespace": NAMESPACE, "Content-Type": "application/json"},
            )
            try:
                data = self._send(req, "AppRole 로그인")
            except _NotFound:
                raise _fail("AppRole 로그인 경로가 없습니다") from None
            tok = (data.get("auth") or {}).get("client_token")
            if not tok:
                raise _fail("AppRole 로그인 응답에 토큰이 없습니다")
            _LOGIN_CACHE[key] = (str(tok), _now())
        return _LOGIN_CACHE[key][0]

    # --- 읽기 --------------------------------------------------------------
    def read(self, doc: str, required: bool = True) -> Any:
        mount, _, rest = doc.partition("/")
        if mount not in MOUNTS or not rest:
            raise _fail(f"알 수 없는 문서 경로입니다: {doc} (마운트는 {', '.join(MOUNTS)})")
        if self.fixture is not None:
            if doc in self.fixture:
                return copy.deepcopy(self.fixture[doc])
            return self._missing(doc, required)
        if doc in self._memo:
            return copy.deepcopy(self._memo[doc])  # 호출자가 문서를 고쳐도 뒤 읽기에 새지 않는다
        try:
            data = self._get(f"{self.addr}/v1/{mount}/data/{rest}", doc)
        except _NotFound:
            return self._missing(doc, required)
        out = (data.get("data") or {}).get("data") or {}
        self._memo[doc] = copy.deepcopy(out)
        return out

    def list_keys(self, mount: str, prefix: str) -> list[str]:
        """KV v2 ``metadata`` 목록(``<마운트>/metadata/<prefix>/?list=true``)의 키. 문서는 ``a``, 폴더는 ``a/``다. 없으면 빈 목록이다."""
        if mount not in MOUNTS:
            raise _fail(f"알 수 없는 마운트입니다: {mount} (마운트는 {', '.join(MOUNTS)})")
        base = prefix.strip("/")
        if self.fixture is not None:
            head = f"{mount}/{base}/"
            rest = [k[len(head) :] for k in self.fixture if k.startswith(head)]
            return sorted({r.split("/")[0] + ("/" if "/" in r else "") for r in rest})
        try:
            data = self._get(f"{self.addr}/v1/{mount}/metadata/{base}/?list=true", f"{mount}/{base}/ (목록)")
        except _NotFound:
            return []
        return [str(k) for k in (data.get("data") or {}).get("keys") or []]

    def _get(self, url: str, what: str) -> Any:
        """토큰을 붙여 GET한다. 공유 토큰이 403이면 AppRole로 한 번 다시 로그인해 되풀이한다. 404는 _NotFound다."""

        def attempt(deferred: bool) -> Any:
            req = urllib.request.Request(url, headers={"X-Vault-Token": self.token(), "X-Vault-Namespace": NAMESPACE})
            return self._send(req, what, defer_denied=deferred)

        try:
            return attempt(True)
        except OpenBaoError as exc:
            # 만료됐을 수 있는 토큰이 403이면 한 번 다시 로그인한다. 다시 로그인할 수 없으면 원래 실패 그대로다.
            if exc.status != 403:
                raise
            try:
                renewed = self._renew()
            except OpenBaoError:
                # 로그인 실패 사유는 이미 표시됐다. 운영자가 막힌 문서를 알 수 있게 원래 403을 낸다.
                if not exc.shown:
                    _emit(str(exc))
                    exc.shown = True
                raise exc from None
            if renewed is None:
                if not exc.shown:
                    _emit(str(exc))
                raise
            return attempt(False)

    @staticmethod
    def _missing(doc: str, required: bool) -> Any:
        if required:
            raise _fail(f"필수 문서가 없습니다: {doc}")
        return {}

    def _context(self) -> ssl.SSLContext | None:
        """https용 TLS 컨텍스트. 한 Reader 안에서 한 번만 만든다."""
        if not self.addr.startswith("https"):
            return None
        if not self._ctx_ready:
            ctx = None
            if not self.verify:
                ctx = ssl._create_unverified_context()
            elif self.cacert:
                try:
                    ctx = ssl.create_default_context(cafile=self.cacert)
                except (OSError, ssl.SSLError) as exc:
                    raise _fail(f"OpenBao CA 파일을 읽을 수 없습니다: {self.cacert} ({type(exc).__name__})") from None
            self._ctx, self._ctx_ready = ctx, True  # 성공했을 때만 보관한다
        return self._ctx

    def _send(self, req: urllib.request.Request, what: str, defer_denied: bool = False) -> Any:
        """``defer_denied``면 403을 표시하지 않고 던진다(호출자가 토큰을 새로 받아 되풀이할 수 있다)."""
        ctx = self._context()
        try:
            with openbao_http.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise _NotFound() from None
            hint = ""
            if 300 <= exc.code < 400:
                hint = " — 리다이렉트는 따르지 않습니다(토큰 재전송 방지). VAULT_ADDR을 활성 노드 주소로 지정하세요"
            raise _fail(
                f"OpenBao 조회 실패: {what} (HTTP {exc.code}){hint}",
                exc.code,
                show=not (defer_denied and exc.code == 403),
            ) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise _fail(f"OpenBao 접속 실패: {what} ({type(exc).__name__})") from None
