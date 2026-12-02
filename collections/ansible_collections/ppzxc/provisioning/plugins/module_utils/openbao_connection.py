"""서버 접속 해석(읽기 전용): Endpoint 선택, 로그인·승격 규칙, via 경유 체인, ssh ProxyCommand.

infra-automation lookup_plugins/openbao_connection.py와 filter_plugins/openbao_ssh.py를 옮겼다. 결정은
``resolve(read, asset, preference, credential=None)`` 순수 함수에 있다. ``read(doc, required=True)``는
``<마운트>/<문서 경로>`` 문서를 돌려주는 함수다(실행 때는 ``openbao_reader.Reader.read``).

Host Agents는 계정 목록(``accounts``)과 삭제 계정을 쓰지 않으므로 ``admin_accounts``는 옮기지 않았다(Operator 공개키
문서를 읽지 않는다).

* 선호 순서 목록에서 Asset에 등록된 첫 Endpoint를 고른다. 접속 성공 여부는 보지 않는다(다른 Endpoint로 넘어가지 않음).
* 로그인: Endpoint에 ``identity: automation``이 있고 Credential이 바뀌지 않았으면 Automation Identity 키로 로그인하고
  Credential ``password``는 승격에만 쓴다. 아니면 그 Credential 자신의 비밀로 로그인한다.
* ``credential=``로 이름을 넘기면(access 절의 admin·bootstrap) Endpoint 기본 Credential 대신 쓰고, 기본과 다르면 자기
  비밀로 로그인한다.
* ``via: <asset>/<endpoint>``는 여러 단을 따라가며 경유지 Endpoint의 기본 Credential·identity를 쓴다. 순환·없는 참조는
  실패다. 경유지는 키 로그인(identity·ssh_key)만 지원한다(비밀번호는 명령행에 남기지 않기 위해 거부).
* ``become.method``는 sudo·su·enable. 비밀번호는 ``become.credential``의 비밀번호이고, 없으면 로그인 Credential의
  ``password``다.
* 결과는 비밀을 담는다(호출 태스크는 no_log). 오류 메시지에는 문서 경로·키 이름만 있다.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ansible.errors import AnsibleError
from ansible_collections.ppzxc.provisioning.plugins.module_utils.raw_provisioning import SSH_LEGACY_ALGORITHMS

Read = Callable[..., Any]

# ConnectTimeout: 응답 없는 경유지에서 시스템 기본(약 2분)씩 멈추지 않게 한다(관리 연결 프로브와 같은 5초).
SSH_FIXED_OPTIONS = (
    "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=no",
    "-o", "UserKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
)  # fmt: skip
KEY_LOGIN_MODES = ("identity", "key")
DEFAULT_PYTHON = "/usr/bin/python3"
_PYTHON_PATH = re.compile(r"/[A-Za-z0-9._+/-]+")


class ConnectionResolutionError(AnsibleError):  # type: ignore[misc]
    """접속 해석 실패. 메시지에는 문서 경로·키 이름만 있고 값(비밀)은 없다."""


def preference_list(value: Any) -> list[str]:
    """선호 순서 입력을 목록으로. 쉼표 문자열(Semaphore 변수)도 받는다."""
    if isinstance(value, str):
        value = [v.strip() for v in value.split(",")]
    if not isinstance(value, list | tuple):
        raise ConnectionResolutionError("preference는 Endpoint 이름 목록이어야 합니다")
    names = [str(v) for v in value if str(v)]
    if not names:
        raise ConnectionResolutionError("preference(Endpoint 선호 순서 목록)가 비어 있습니다")
    return names


def _need(doc: Mapping[str, Any], key: str, where: str) -> Any:
    """문서의 필수 키. 없으면 어느 문서인지 밝히고(값은 밝히지 않고) 실패한다."""
    if doc.get(key) in (None, ""):
        raise ConnectionResolutionError(f"{where}에 {key}가 없습니다")
    return doc[key]


def _endpoint_fields(ep: Mapping[str, Any], where: str) -> dict[str, Any]:
    return {k: _need(ep, k, where) for k in ("protocol", "address", "port")}


def _select_endpoint(endpoints: Mapping[str, Any], asset: str, preference: Sequence[str]) -> tuple[str, Any]:
    name = next((p for p in preference if p in endpoints), None)
    if name is None:
        raise ConnectionResolutionError(
            f"{asset}에 선호 순서 {list(preference)}의 Endpoint가 하나도 등록돼 있지 않습니다"
        )
    return name, endpoints[name]


def _credential(read: Read, asset: str, name: str) -> Any:
    return read(f"secrets/assets/{asset}/credentials/{name}")


def _login(read: Read, asset: str, endpoint: Mapping[str, Any], credential: str, overridden: bool) -> dict[str, Any]:
    where = f"Credential {asset}/{credential}"
    doc = _credential(read, asset, credential)
    kind = doc.get("type")
    out: dict[str, Any]
    if endpoint.get("identity") and not overridden:
        username = _need(doc, "username", where)
        key = read("secrets/automation/ssh")
        out = {
            "mode": "identity",
            "username": username,
            "private_key": _need(key, "private_key", "secrets/automation/ssh"),
        }
        if key.get("passphrase"):
            out["passphrase"] = key["passphrase"]
        return out
    if kind == "password":
        out = {"mode": "password", "password": _need(doc, "password", where)}
        if doc.get("username"):
            out["username"] = doc["username"]
    elif kind == "ssh_key":
        out = {
            "mode": "key",
            "username": _need(doc, "username", where),
            "private_key": _need(doc, "private_key", where),
        }
        if doc.get("passphrase"):
            out["passphrase"] = doc["passphrase"]
    elif kind == "api_token":
        out = {"mode": "token", "token": _need(doc, "token", where)}
    else:
        raise ConnectionResolutionError(f"{where}의 type을 알 수 없습니다")
    if endpoint["protocol"] == "ssh":
        _need(out, "username", where + "(ssh 로그인)")  # 계정 없이 접속하면 컨트롤러 사용자로 시도하게 된다
    return out


def _become(read: Read, asset: str, endpoint: Mapping[str, Any], login_credential: str) -> dict[str, Any]:
    spec = endpoint.get("become")
    if not spec:
        return {}
    name = spec.get("credential") or login_credential
    password = _credential(read, asset, name).get("password")
    _need(spec, "method", f"{asset}/{login_credential}의 become")
    if spec["method"] == "su" and not password:
        raise ConnectionResolutionError(f"su 승격에는 비밀번호가 필요합니다({asset}/{name})")
    return {"method": spec["method"], "password": password}


def _via_chain(read: Read, via: str | None) -> list[dict[str, Any]]:
    hops: list[dict[str, Any]] = []
    seen: set[str] = set()
    while via:
        if via in seen:
            raise ConnectionResolutionError(f"via 순환입니다: {via}")
        seen.add(via)
        asset, _, name = via.partition("/")
        endpoints = read(f"inventory/assets/{asset}/endpoints", True) if asset else {}
        if name not in endpoints:
            raise ConnectionResolutionError(f"via 대상 Endpoint가 없습니다: {via}")
        ep = endpoints[name]
        where = f"{asset}/endpoints의 {name}"
        cred = _need(ep, "credential", where)
        hops.append(
            {
                "asset": asset,
                "endpoint": name,
                **_endpoint_fields(ep, where),
                "credential": cred,
                "login": _login(read, asset, ep, cred, False),
            }
        )
        via = ep.get("via")
    hops.reverse()  # 컨트롤러에서 가까운 경유지가 먼저
    return hops


def resolve(read: Read, asset: str, preference: Sequence[str], credential: str | None = None) -> dict[str, Any]:
    """Asset 하나의 접속(주소·포트·로그인·승격·경유). 결과는 비밀을 담는다."""
    name, ep = _select_endpoint(read(f"inventory/assets/{asset}/endpoints"), asset, preference)
    where = f"{asset}/endpoints의 {name}"
    default_cred = _need(ep, "credential", where)
    cred = credential or default_cred
    login = _login(read, asset, ep, cred, cred != default_cred)
    return {
        "asset": asset,
        "endpoint": name,
        **_endpoint_fields(ep, where),
        "credential": cred,
        "login": login,
        "become": _become(read, asset, ep, cred),
        # 비밀번호 접속 예외(MON-020 게이트): identity 없는 ssh Endpoint를 Credential 자신의 비밀번호로 로그인할 때만이다.
        # identity가 없어도 ssh_key Credential로 로그인하면 키 접속이라 예외가 아니다.
        "password_auth_exception": ep["protocol"] == "ssh" and not ep.get("identity") and login["mode"] == "password",
        "via": _via_chain(read, ep.get("via")),
        # 이 Endpoint 자신의 값(없으면 None). 경유지 Endpoint의 값은 보지 않는다. 최종 값은 legacy_algorithms()가 정한다.
        "legacy_algorithms": ep.get("legacy_algorithms"),
    }


def legacy_algorithms(host: str, env: Any, endpoint: Any, inventory: Any) -> bool:
    """SSH 구식 알고리즘을 쓸지: env(호스트 → bool 맵) > Endpoint ``legacy_algorithms`` > 인벤토리 > false.

    None은 값 없음이다. 값은 bool만 받는다(``"yes"``·``"true"``·1은 호스트 이름을 담아 실패).
    """
    if env is not None and not isinstance(env, Mapping):
        raise ConnectionResolutionError(
            f"'{host}': Extra variable ssh_legacy_algorithms는 호스트 → bool 맵이어야 합니다"
        )
    layers = (
        ("Extra variable ssh_legacy_algorithms", (env or {}).get(host)),
        ("Endpoint legacy_algorithms", endpoint),
        ("인벤토리 호스트 변수 ssh_legacy_algorithms", inventory),
    )
    for source, value in layers:
        if value is None:
            continue
        if not isinstance(value, bool):
            raise ConnectionResolutionError(f"'{host}'의 {source} 값은 true 또는 false여야 합니다: {value!r}")
        return value
    return False


def host_connections(
    read: Read, asset: str, preference: Sequence[str], requires_access: bool = False, legacy: Any = None
) -> dict[str, Any]:
    """호스트 하나의 접속 해석 묶음: Asset 문서, 관리·부트스트랩 연결.

    같은 읽기 함수(``Reader.read``는 한 객체 안에서 문서를 다시 읽지 않는다)로 한 번에 만들어 같은 문서를 여러 번 HTTP로
    읽지 않는다. 관리 Credential 이름은 ``access.admin_credentials``의 첫째, 부트스트랩은
    ``access.bootstrap_credential``이다(둘 다 없으면 관리 연결은 Endpoint 기본 Credential, 부트스트랩 연결은 비어 있다).
    ``requires_access``(프로비저닝 대상)면 access 절이 없을 때 연결을 해석하기 전에 실패한다.

    ``legacy``는 Ansible 변수 ``ssh_legacy_algorithms``의 값이다. Extra variable(맵)과 인벤토리 호스트 변수(bool)가 같은
    이름이라 Ansible이 둘을 합쳐 하나만 준다: 맵이면 env 층, 아니면 인벤토리 층이다(맵이 있으면 인벤토리 값은 가려진다).
    """
    env, inventory = (legacy, None) if isinstance(legacy, Mapping) else (None, legacy)
    doc = read(f"inventory/assets/{asset}")
    access = doc.get("access") or {}
    admin = next(iter(access.get("admin_credentials") or []), "") or ""
    boot = access.get("bootstrap_credential") or ""
    if requires_access and not (admin and boot):
        raise ConnectionResolutionError(
            f"[ACCESS-MISSING] '{asset}'의 Asset 문서(inventory/assets/{asset})에 access.admin_credentials 또는 "
            "access.bootstrap_credential이 없습니다. 프로비저닝 대상은 access 절이 필수입니다(실행 변수로 대신 줄 수 없습니다)."
        )
    admin_conn = resolve(read, asset, preference, admin or None)
    return {
        "asset": doc,
        "admin_credential": admin,
        "bootstrap_credential": boot,
        "admin": admin_conn,
        "bootstrap": resolve(read, asset, preference, boot) if boot else {},
        # 관리·부트스트랩은 같은 Endpoint라 값이 같다
        "legacy_algorithms": legacy_algorithms(asset, env, admin_conn["legacy_algorithms"], inventory),
        # 선언된 관리 계정 이름은 항상 준다(삭제 대상 충돌 검사가 계정 목록 없이도 관리 계정을 지킨다).
        "admin_names": [
            _credential(read, asset, n).get("username") or "" for n in (access.get("admin_credentials") or [])
        ],
    }


def connection_summary(conn: Mapping[str, Any]) -> dict[str, Any]:
    """``resolve`` 결과에서 비밀을 뺀 요약(로그·팩트로 공개해도 되는 값만)."""
    login = conn["login"]
    return {
        "asset": conn["asset"],
        "endpoint": conn["endpoint"],
        "protocol": conn["protocol"],
        "address": conn["address"],
        "port": conn["port"],
        "credential": conn["credential"],
        "login_mode": login["mode"],
        "username": login.get("username", ""),
        "become_method": (conn.get("become") or {}).get("method", ""),
        "password_auth_exception": conn["password_auth_exception"],
        "via": [
            dict(
                {k: hop[k] for k in ("asset", "endpoint", "protocol", "address", "port", "credential")},
                login_mode=hop["login"]["mode"],
            )
            for hop in conn["via"]
        ],
    }


def ssh_proxy_command(hops: Sequence[Mapping[str, Any]], key_files: Sequence[str], host: str, port: Any) -> str:
    """via 체인을 ssh ProxyCommand로. ``key_files``는 hop과 같은 순서의 개인키 임시 파일 경로다."""
    if not hops:
        raise ConnectionResolutionError(
            "ProxyCommand에는 경유지가 하나 이상 필요합니다(경유지 없는 연결은 직접 접속입니다)"
        )
    if len(hops) != len(key_files):
        raise ConnectionResolutionError("경유지 수와 키 파일 수가 다릅니다")

    def reach(n: int, target_host: str, target_port: Any) -> str:
        hop, key = hops[n - 1], key_files[n - 1]
        login = hop["login"]
        if login.get("mode") not in KEY_LOGIN_MODES or not key:
            raise ConnectionResolutionError(
                f"경유지 {hop['asset']}/{hop['endpoint']}는 키 로그인만 지원합니다(비밀번호 경유지는 쓸 수 없습니다)"
            )
        parts = ["ssh", "-W", f"{target_host}:{target_port}", *SSH_FIXED_OPTIONS]
        parts += ["-i", key, "-p", str(hop["port"]), f"{login['username']}@{hop['address']}"]
        if n > 1:
            parts += ["-o", "ProxyCommand=" + reach(n - 1, hop["address"], hop["port"])]
        return shlex.join(parts)

    return reach(len(hops), host, port)


def ssh_options(
    hops: Sequence[Mapping[str, Any]], key_files: Sequence[str], host: str, port: Any, legacy: bool = False
) -> list[str]:
    """ssh 접속 옵션(argv 조각): 경유지가 있으면 ProxyCommand, ``legacy``면 구식 알고리즘(최종 호스트에만).

    프로브 argv와 ``ansible_ssh_common_args``(``shlex.join``)가 이 목록 하나에서 나온다. 둘 다 없으면 빈 목록.
    """
    out = ["-o", "ProxyCommand=" + ssh_proxy_command(hops, key_files, host, port)] if hops else []
    return out + (list(SSH_LEGACY_ALGORITHMS) if legacy else [])


def ssh_common_args(
    hops: Sequence[Mapping[str, Any]], key_files: Sequence[str], host: str, port: Any, legacy: bool = False
) -> str:
    """``ansible_ssh_common_args`` 값(``ssh_options``를 셸 인용으로 이은 것). 옵션이 없으면 빈 문자열."""
    return shlex.join(ssh_options(hops, key_files, host, port, legacy))


def python_interpreter_problem(value: Any) -> str | None:
    """원격 Python 경로가 안 되는 이유(맞으면 None).

    컨트롤러(Semaphore)의 venv 경로가 원격으로 새는 사고를 막는다: 절대 경로여야 하고(그래서 ``auto_silent`` 같은 값도
    걸러진다) ``venv``·``semaphore``(대소문자 무시)가 들어가거나 ``/tmp/`` 아래이면 안 된다.
    """
    if not isinstance(value, str) or not _PYTHON_PATH.fullmatch(value) or ".." in value.split("/"):
        return "절대 경로(영숫자·._+-/)여야 합니다"
    lowered = value.lower()
    if "semaphore" in lowered or "venv" in lowered or lowered.startswith("/tmp/"):
        return "컨트롤러의 venv·semaphore·임시 경로는 원격 호스트에서 쓸 수 없습니다"
    return None


def python_interpreter(value: Any) -> str:
    """Asset 문서 ``access.python_interpreter``(선택)를 원격 Python 경로로. 비면 기본 /usr/bin/python3, 잘못된 값은 실패."""
    if value in (None, ""):
        return DEFAULT_PYTHON
    problem = python_interpreter_problem(value)
    if problem:
        raise ConnectionResolutionError(f"access.python_interpreter가 올바르지 않습니다: {problem}")
    return str(value)
