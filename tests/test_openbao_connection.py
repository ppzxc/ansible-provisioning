"""접속 해석 공용 읽기 지점의 결정 규칙 (Spec #511 / Ticket-12, #523).

결정 함수(`resolve`·`admin_accounts`)는 문서를 돌려주는 `read` 함수만 받는 순수 함수라서 가짜 서버 없이 직접 시험한다.
데이터는 `tests/fixtures/openbao_docs/valid`(가짜 값만)다. 읽기 지점(`openbao_doc`) 자체는 공용 가짜 OpenBao로 시험한다.
"""

import copy

import openbao_validation as ov
import pytest
from _helpers import ROOT_DIR
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    ConnectionResolutionError as ConnectionError_,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    connection_summary as openbao_connection_summary,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    host_connections,
    preference_list,
    resolve,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    python_interpreter as openbao_python_interpreter,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    ssh_common_args as openbao_ssh_common_args,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    ssh_proxy_command as openbao_ssh_proxy_command,
)

VALID = ROOT_DIR / "tests" / "fixtures" / "openbao_docs" / "valid"


@pytest.fixture
def store():
    return copy.deepcopy(ov.load_tree(VALID))


def reader(store):
    def read(doc, required=True):
        if doc in store:
            return store[doc]
        if required:
            raise ConnectionError_("문서 없음: %s" % doc)
        return {}

    return read


# --- Endpoint 선택 ---------------------------------------------------------------------------------------------------


@pytest.mark.spec("BAO-010")
def test_first_registered_endpoint_of_the_preference_list_is_chosen(store):
    r = reader(store)
    assert resolve(r, "host-c", ["ssh", "telnet"])["endpoint"] == "ssh"
    assert resolve(r, "host-c", ["telnet", "ssh"])["endpoint"] == "telnet"
    assert resolve(r, "host-c", ["https", "telnet", "ssh"])["endpoint"] == "telnet"  # 등록 안 된 https는 건너뛴다


@pytest.mark.spec("BAO-010")
def test_no_registered_endpoint_in_the_preference_list_is_an_error(store):
    with pytest.raises(ConnectionError_, match="선호 순서"):
        resolve(reader(store), "host-a", ["telnet", "https"])


@pytest.mark.spec("BAO-010")
def test_selection_does_not_look_at_reachability_so_there_is_no_failover(store):
    # 선택은 문서만 본다. ssh가 등록돼 있으면 telnet이 아무리 멀쩡해도 ssh 하나만 돌려준다.
    out = resolve(reader(store), "host-c", ["ssh", "telnet"])
    assert (out["endpoint"], out["protocol"], out["port"]) == ("ssh", "ssh", 22)


# --- 로그인 규칙과 비밀번호 접속 예외 ---------------------------------------------------------------------------------


@pytest.mark.spec("BAO-011")
def test_identity_logs_in_with_the_automation_key_and_keeps_the_password_for_become_only(store):
    out = resolve(reader(store), "host-a", ["ssh"])
    assert out["login"] == {"mode": "identity", "username": "admin01", "private_key": "/fake/path/to/automation_key"}
    assert out["become"] == {"method": "sudo", "password": "fake-pw-admin01"}
    assert out["password_auth_exception"] is False
    assert "password" not in out["login"]


@pytest.mark.spec("BAO-011")
def test_without_identity_the_credential_logs_in_with_its_own_secret_and_is_a_password_exception(store):
    out = resolve(reader(store), "host-b", ["ssh"])
    assert out["login"] == {"mode": "password", "username": "root", "password": "fake-pw-root-0008"}
    assert out["password_auth_exception"] is True


@pytest.mark.spec("BAO-011")
def test_an_automation_passphrase_travels_with_the_identity_key(store):
    store["secrets/automation/ssh"]["passphrase"] = "fake-pass-automation"
    assert resolve(reader(store), "host-a", ["ssh"])["login"]["passphrase"] == "fake-pass-automation"


@pytest.mark.spec("BAO-011")
def test_an_ssh_key_credential_without_identity_logs_in_with_its_own_key(store):
    store["inventory/assets/host-a/endpoints"]["ssh"].pop("identity")
    out = resolve(reader(store), "host-a", ["ssh"])
    assert out["login"] == {
        "mode": "key",
        "username": "admin01",
        "private_key": "/fake/path/to/key",
        "passphrase": "fake-pass-0002",
    }
    assert (
        out["password_auth_exception"] is False
    )  # 키로 로그인하면 비밀번호 접속 예외가 아니다(MON-020 게이트가 통과시키면 안 된다)


@pytest.mark.spec("BAO-011")
def test_a_password_login_on_an_identity_endpoint_override_is_not_a_password_exception(store):
    """Endpoint가 identity면 bootstrap Credential을 비밀번호로 쓰는 조회도 예외가 아니다(예외는 identity 없는 Endpoint만)."""
    out = resolve(reader(store), "host-a", ["ssh"], credential="root")
    assert out["login"]["mode"] == "password" and out["password_auth_exception"] is False


@pytest.mark.spec("BAO-011")
def test_a_non_ssh_endpoint_is_never_a_password_exception(store):
    assert resolve(reader(store), "host-d", ["https"])["password_auth_exception"] is False


@pytest.mark.spec("BAO-011")
def test_a_credential_name_override_logs_in_with_that_credentials_own_secret_even_on_an_identity_endpoint(store):
    out = resolve(reader(store), "host-a", ["ssh"], credential="root")
    assert out["credential"] == "root"
    assert out["login"] == {"mode": "password", "username": "root", "password": "fake-pw-root-0001"}
    assert out["become"] == {"method": "sudo", "password": "fake-pw-root-0001"}


@pytest.mark.spec("BAO-011")
def test_overriding_with_the_endpoints_own_credential_keeps_the_identity_login(store):
    assert resolve(reader(store), "host-a", ["ssh"], credential="admin01")["login"]["mode"] == "identity"


@pytest.mark.spec("BAO-011")
def test_identity_needs_a_username_on_the_credential(store):
    store["secrets/assets/host-a/credentials/admin01"] = {"type": "password", "password": "fake-pw"}
    with pytest.raises(ConnectionError_, match="username"):
        resolve(reader(store), "host-a", ["ssh"])


# --- become ----------------------------------------------------------------------------------------------------------


@pytest.mark.spec("BAO-012")
def test_su_takes_the_become_credentials_password(store):
    assert resolve(reader(store), "host-b", ["ssh"])["become"] == {"method": "su", "password": "fake-pw-root-0008"}


@pytest.mark.spec("BAO-012")
def test_enable_takes_the_enable_credentials_password(store):
    out = resolve(reader(store), "host-c", ["ssh"])
    assert out["become"] == {"method": "enable", "password": "fake-pw-enable-0011"}


@pytest.mark.spec("BAO-012")
def test_an_endpoint_without_become_has_no_become_result(store):
    assert resolve(reader(store), "host-c", ["telnet"])["become"] == {}


@pytest.mark.spec("BAO-012")
def test_su_without_any_password_is_an_error(store):
    store["inventory/assets/host-b/endpoints"]["ssh"]["become"].pop("credential")
    store["secrets/assets/host-b/credentials/root"] = {"type": "ssh_key", "username": "root", "private_key": "/k"}
    with pytest.raises(ConnectionError_, match="su"):
        resolve(reader(store), "host-b", ["ssh"])


# --- via 체인 --------------------------------------------------------------------------------------------------------


@pytest.mark.spec("BAO-013")
def test_via_becomes_a_hop_using_the_hop_endpoints_default_credential_and_identity(store):
    out = resolve(reader(store), "host-c", ["ssh"])
    (hop,) = out["via"]
    assert (hop["asset"], hop["endpoint"], hop["address"], hop["port"]) == ("host-a", "ssh", "192.0.2.11", 22)
    assert hop["login"] == {"mode": "identity", "username": "admin01", "private_key": "/fake/path/to/automation_key"}


@pytest.mark.spec("BAO-013")
def test_multi_hop_chain_is_listed_controller_side_first(store):
    out = resolve(reader(store), "host-d", ["https"])
    assert [(h["asset"], h["endpoint"]) for h in out["via"]] == [("host-a", "ssh"), ("host-c", "ssh")]
    assert out["via"][1]["login"]["mode"] == "password"  # 경유지도 자기 기본 Credential을 쓴다
    assert out["login"]["mode"] == "token"


@pytest.mark.spec("BAO-013")
def test_a_via_cycle_is_an_error(store):
    store["inventory/assets/host-a/endpoints"]["ssh"]["via"] = "host-d/https"
    with pytest.raises(ConnectionError_, match="순환"):
        resolve(reader(store), "host-d", ["https"])


@pytest.mark.spec("BAO-013")
def test_a_missing_via_target_is_an_error(store):
    store["inventory/assets/host-c/endpoints"]["ssh"]["via"] = "host-z/ssh"
    with pytest.raises(ConnectionError_, match="host-z"):
        resolve(reader(store), "host-c", ["ssh"])


# --- ProxyCommand ----------------------------------------------------------------------------------------------------


def _hop(asset, address, port, user):
    return {
        "asset": asset,
        "endpoint": "ssh",
        "protocol": "ssh",
        "address": address,
        "port": port,
        "login": {"mode": "identity", "username": user, "private_key": "ignored"},
    }


@pytest.mark.spec("BAO-013")
def test_two_hop_proxy_command_nests_each_hops_user_port_and_key():
    import shlex

    hops = [_hop("a", "192.0.2.21", 2201, "u1"), _hop("b", "192.0.2.22", 2202, "u2")]
    cmd = openbao_ssh_proxy_command(hops, ["/k/1", "/k/2"], "192.0.2.30", 22)
    fixed = [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        "IdentitiesOnly=yes",
    ]
    inner = ["ssh", "-W", "192.0.2.22:2202"] + fixed + ["-i", "/k/1", "-p", "2201", "u1@192.0.2.21"]
    outer = (
        ["ssh", "-W", "192.0.2.30:22"]
        + fixed
        + ["-i", "/k/2", "-p", "2202", "u2@192.0.2.22", "-o", "ProxyCommand=" + shlex.join(inner)]
    )
    assert shlex.split(cmd) == outer


@pytest.mark.spec("BAO-013")
def test_every_hop_has_a_connect_timeout_and_a_proxy_command_without_hops_is_a_clear_error():
    hops = [
        {"asset": "a", "endpoint": "ssh", "address": "192.0.2.1", "port": 22, "login": {"mode": "key", "username": "u"}}
    ]
    assert "ConnectTimeout=5" in openbao_ssh_proxy_command(hops, ["/k"], "192.0.2.30", 22)
    with pytest.raises(Exception, match="경유지가 하나 이상"):
        openbao_ssh_proxy_command([], [], "192.0.2.30", 22)


@pytest.mark.spec("BAO-013")
def test_common_args_wrap_the_proxy_command_and_are_empty_without_hops():
    assert openbao_ssh_common_args([], [], "192.0.2.30", 22) == ""
    args = openbao_ssh_common_args([_hop("a", "192.0.2.21", 22, "u1")], ["/k/1"], "192.0.2.30", 22)
    assert args.startswith("-o 'ProxyCommand=") and "192.0.2.21" in args


@pytest.mark.spec("BAO-013")
def test_a_password_hop_is_refused_by_the_ssh_proxy_builder():
    hop = _hop("a", "192.0.2.21", 22, "u1")
    hop["login"] = {"mode": "password", "username": "u1", "password": "fake"}
    with pytest.raises(Exception, match="키 로그인"):
        openbao_ssh_proxy_command([hop], [None], "192.0.2.30", 22)


# --- 읽기 지점(openbao_doc.Reader) -----------------------------------------------------------------------------------

from ansible_collections.ppzxc.provisioning.plugins.module_utils import openbao_reader as openbao_doc
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_reader import NAMESPACE, OpenBaoError, Reader


@pytest.fixture(autouse=True)
def _clean_login_cache(monkeypatch):
    openbao_doc._LOGIN_CACHE.clear()
    for name in (
        "VAULT_ADDR",
        "VAULT_TOKEN",
        "VAULT_ROLE_ID",
        "VAULT_SECRET_ID",
        "VAULT_NAMESPACE",
        "VAULT_MOUNT",
        "VAULT_SKIP_VERIFY",
        "VAULT_CACERT",
    ):
        monkeypatch.delenv(name, raising=False)


def _vars(fake, **extra):
    return {"vault_addr": fake.url, "vault_role_id": "fake-role", "vault_secret_id": "fake-secret", **extra}


@pytest.mark.spec("BAO-001")
def test_reader_sends_the_infra_namespace_and_the_mount_path_and_ignores_namespace_overrides(fake_openbao, monkeypatch):
    monkeypatch.setenv("VAULT_NAMESPACE", "other/ns")
    monkeypatch.setenv("VAULT_MOUNT", "secret")
    doc = Reader(_vars(fake_openbao, vault_namespace="x", vault_mount="y")).read("inventory/assets/host-a")
    assert doc["type"] == "server"
    (read,) = fake_openbao.reads()
    assert (read.namespace, read.mount, read.doc) == (NAMESPACE, "inventory", "assets/host-a")


@pytest.mark.spec("BAO-001")
def test_a_missing_document_fails_unless_the_caller_says_it_is_optional(fake_openbao):
    reader = Reader(_vars(fake_openbao))
    with pytest.raises(OpenBaoError, match="inventory/assets/host-z"):
        reader.read("inventory/assets/host-z")
    assert reader.read("inventory/assets/host-z", required=False) == {}


@pytest.mark.spec("BAO-001")
def test_a_denied_document_always_fails_and_never_echoes_the_response(fake_openbao):
    fake_openbao.deny("secrets", "automation/ssh")
    with pytest.raises(OpenBaoError) as err:
        Reader(_vars(fake_openbao)).read("secrets/automation/ssh", required=False)
    assert "403" in str(err.value) and "permission denied" not in str(err.value)


@pytest.mark.spec("BAO-001")
def test_unknown_mounts_are_refused_before_any_request(fake_openbao):
    with pytest.raises(OpenBaoError, match="마운트"):
        Reader(_vars(fake_openbao)).read("secret/hosts/host-a")
    assert fake_openbao.requests == []


@pytest.mark.spec("BAO-002")
def test_a_token_from_one_login_serves_every_later_read(fake_openbao):
    token = Reader(_vars(fake_openbao)).token()
    shared = _vars(fake_openbao, _vault_token=token)
    for doc in ("inventory/assets/host-a", "inventory/assets/host-b/endpoints"):
        Reader(shared).read(doc)
    assert len(fake_openbao.logins()) == 1


@pytest.mark.spec("BAO-002")
def test_a_plain_token_is_never_a_way_in_only_approle_or_the_shared_login_token(fake_openbao, monkeypatch):
    """VAULT_TOKEN·vault_token 대체 경로는 없다(Spec #511 user story 41). 운영자 토큰은 scripts/ 쪽 도구만 쓴다."""
    monkeypatch.setenv("VAULT_TOKEN", "operator-token")
    only_token = {"vault_addr": fake_openbao.url, "vault_token": "operator-token"}
    with pytest.raises(OpenBaoError, match="AppRole"):
        Reader(only_token).read("inventory/assets/host-a")
    assert fake_openbao.requests == []
    with pytest.raises(OpenBaoError, match="AppRole"):
        Reader({"vault_addr": fake_openbao.url}).token()


@pytest.mark.spec("BAO-003")
def test_https_certificates_are_verified_unless_the_variable_or_env_turns_it_off(monkeypatch):
    assert Reader({}).verify is True
    assert Reader({"vault_validate_certs": False}).verify is False
    assert Reader({"vault_validate_certs": "false"}).verify is False
    assert Reader({"vault_validate_certs": "true"}).verify is True
    monkeypatch.setenv("VAULT_SKIP_VERIFY", "true")
    assert Reader({}).verify is False


@pytest.mark.spec("BAO-003")
def test_a_private_ca_is_given_by_variable_or_env_not_by_turning_verification_off(monkeypatch):
    assert Reader({"vault_cacert": "/etc/pki/ca.pem"}).cacert == "/etc/pki/ca.pem"
    monkeypatch.setenv("VAULT_CACERT", "/etc/pki/env-ca.pem")
    assert Reader({}).cacert == "/etc/pki/env-ca.pem"


@pytest.mark.spec("BAO-003")
def test_an_unreadable_ca_file_is_an_openbao_error_not_a_raw_exception():
    reader = Reader(
        {
            "vault_addr": "https://127.0.0.1:1",
            "vault_cacert": "/nonexistent/ca.pem",
            "vault_role_id": "r",
            "vault_secret_id": "s",
        }
    )
    with pytest.raises(OpenBaoError, match="CA"):
        reader.read("inventory/assets/host-a")


@pytest.mark.spec("BAO-003")
def test_a_ca_file_that_is_not_pem_is_an_openbao_error_naming_the_file(tmp_path):
    bad = tmp_path / "bad.pem"
    bad.write_text("not a certificate")
    reader = Reader(
        {"vault_addr": "https://127.0.0.1:1", "vault_cacert": str(bad), "vault_role_id": "r", "vault_secret_id": "s"}
    )
    with pytest.raises(OpenBaoError, match="bad.pem"):
        reader.read("inventory/assets/host-a")


@pytest.mark.spec("BAO-001")
def test_openbao_fixture_answers_without_any_network_and_is_the_only_source():
    fixture = {"inventory/assets/host-a": {"type": "server"}}
    reader = Reader({"openbao_fixture": fixture, "vault_addr": "http://127.0.0.1:1"})
    assert reader.token() == ""
    assert reader.read("inventory/assets/host-a") == {"type": "server"}
    with pytest.raises(OpenBaoError, match="필수 문서"):
        reader.read("secrets/automation/ssh")


@pytest.mark.spec("BAO-001")
def test_default_fixture_documents_all_match_the_index():
    from openbao_fake import default_store

    for path in default_store():
        assert ov.resolve_schema(path) is not None, path


@pytest.mark.spec("BAO-014")
def test_host_connections_equal_the_separate_resolutions_and_read_each_document_once(store):
    reads = []

    def counting(doc, required=True):
        reads.append(doc)
        return reader(store)(doc, required)

    memo = {}

    def memoized(doc, required=True):  # Reader.read와 같은 규칙: 읽은 문서는 다시 읽지 않는다
        if doc not in memo:
            memo[doc] = counting(doc, required)
        return memo[doc]

    out = host_connections(memoized, "host-a", ["ssh"])
    admin = store["inventory/assets/host-a"]["access"]["admin_credentials"][0]
    assert out["admin"] == resolve(reader(store), "host-a", ["ssh"], credential=admin)
    assert out["asset"] == store["inventory/assets/host-a"] and out["admin_credential"] == admin
    assert len(reads) == len(set(reads))


@pytest.mark.spec("BAO-014")
def test_host_connections_without_an_access_clause_use_the_default_credential_and_have_no_bootstrap(store):
    store["inventory/assets/host-a"].pop("access")
    out = host_connections(reader(store), "host-a", ["ssh"])
    assert out["admin_credential"] == "" and out["bootstrap"] == {}
    assert out["admin"] == resolve(reader(store), "host-a", ["ssh"])


@pytest.mark.spec("BAO-014")
def test_host_connections_stop_before_resolving_when_a_provisioning_target_has_no_access_clause(store):
    store["inventory/assets/host-a"].pop("access")
    with pytest.raises(ConnectionError_, match=r"ACCESS-MISSING.*host-a"):
        host_connections(reader(store), "host-a", ["ssh"], requires_access=True)
    store["inventory/assets/host-a"]["access"] = {"admin_credentials": ["admin01"]}  # bootstrap이 없어도 실패
    with pytest.raises(ConnectionError_, match="ACCESS-MISSING"):
        host_connections(reader(store), "host-a", ["ssh"], requires_access=True)


@pytest.mark.parametrize("value", ["/usr/bin/python3", "/usr/local/bin/python3.11", "/opt/py/bin/python"])
@pytest.mark.spec("BAO-016")
def test_a_plain_absolute_python_path_is_accepted(value):
    assert openbao_python_interpreter(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "python3",
        "/srv/semaphore/venv/bin/python",
        "/home/x/.venv/bin/python",
        "/tmp/py/python",
        "auto_silent",
        "/opt/Semaphore/bin/python",
        "/home/x/.VENV/bin/python",
        "/usr/bin/../bin/python",
        "/usr/bin/python3; rm",
        7,
    ],
)
@pytest.mark.spec("BAO-016")
def test_a_relative_venv_semaphore_or_temporary_python_path_is_refused(value):
    with pytest.raises(Exception, match="python_interpreter"):
        openbao_python_interpreter(value)


@pytest.mark.spec("BAO-016")
def test_an_empty_python_value_means_the_default():
    assert openbao_python_interpreter("") == openbao_python_interpreter(None) == "/usr/bin/python3"


@pytest.mark.spec("BAO-011")
def test_the_connection_summary_carries_no_secret(store):
    summary = openbao_connection_summary(resolve(reader(store), "host-d", ["https"]))
    text = repr(summary)
    for secret in ("fake-api-0012", "fake-pw", "/fake/path"):
        assert secret not in text
    assert summary["login_mode"] == "token" and [h["asset"] for h in summary["via"]] == ["host-a", "host-c"]


@pytest.mark.spec("BAO-011")
def test_an_ssh_login_without_a_username_is_an_error_not_the_controller_user(store):
    store["secrets/assets/host-b/credentials/root"] = {"type": "password", "password": "fake-pw"}
    with pytest.raises(ConnectionError_, match="host-b/root.*username"):
        resolve(reader(store), "host-b", ["ssh"])


@pytest.mark.spec("BAO-011")
def test_a_document_missing_a_required_key_names_the_document_not_a_key_error(store):
    store["secrets/automation/ssh"] = {"public_key": "ssh-ed25519 AAAAFAKE"}
    with pytest.raises(ConnectionError_, match="secrets/automation/ssh.*private_key"):
        resolve(reader(store), "host-a", ["ssh"])
    store["inventory/assets/host-b/endpoints"]["ssh"]["become"] = {"credential": "root"}
    with pytest.raises(ConnectionError_, match="become.*method"):
        resolve(reader(store), "host-b", ["ssh"])


@pytest.mark.spec("BAO-011")
def test_an_endpoint_missing_address_names_the_endpoint(store):
    store["inventory/assets/host-a/endpoints"]["ssh"].pop("address")
    with pytest.raises(ConnectionError_, match="host-a/endpoints.*address"):
        resolve(reader(store), "host-a", ["ssh"])
    store["inventory/assets/host-c/endpoints"]["ssh"]["via"] = "host-a/ssh"
    store["inventory/assets/host-a/endpoints"]["ssh"]["address"] = "192.0.2.11"
    store["inventory/assets/host-a/endpoints"]["ssh"].pop("port")
    with pytest.raises(ConnectionError_, match="host-a/endpoints.*port"):
        resolve(reader(store), "host-c", ["ssh"])


@pytest.mark.spec("BAO-010")
def test_a_string_preference_is_split_on_commas_not_into_characters():
    assert preference_list("ssh, telnet") == ["ssh", "telnet"]
    assert preference_list(["ssh"]) == ["ssh"]


@pytest.mark.spec("BAO-011")
def test_a_credential_override_on_an_endpoint_without_a_default_credential_names_the_endpoint(store):
    store["inventory/assets/host-a/endpoints"]["ssh"].pop("credential")
    with pytest.raises(ConnectionError_, match="host-a/endpoints.*credential"):
        resolve(reader(store), "host-a", ["ssh"], credential="root")


@pytest.mark.parametrize("bad", ["", ",", [], {"a": 1}, 7])
@pytest.mark.spec("BAO-010")
def test_a_bad_preference_is_a_readable_error(bad):
    with pytest.raises(ConnectionError_, match="preference"):
        preference_list(bad)


@pytest.mark.spec("BAO-002")
def test_a_cached_login_older_than_the_token_ttl_minus_margin_is_dropped_and_logged_in_again(fake_openbao, monkeypatch):
    """장수 프로세스의 캐시 토큰이 만료돼도 정책 거부로 오인한 403으로 실패하지 않는다(최종 리뷰 6차 2번)."""
    core = openbao_doc
    clock = [1000.0]
    monkeypatch.setattr(core, "_now", lambda: clock[0])
    Reader(_vars(fake_openbao)).token()
    clock[0] += core.LOGIN_TTL - core.LOGIN_MARGIN - 1
    Reader(_vars(fake_openbao)).token()
    assert len(fake_openbao.logins()) == 1  # 아직 여유 안: 캐시를 쓴다
    clock[0] += 2
    reader = Reader(_vars(fake_openbao))
    assert reader.read("inventory/assets/host-a")["type"] == "server"
    assert len(fake_openbao.logins()) == 2  # 여유를 넘기면 버리고 다시 로그인한다


@pytest.mark.spec("BAO-002")
def test_a_policy_denial_on_a_fresh_cached_login_is_not_retried_with_another_login(fake_openbao):
    fake_openbao.deny("secrets", "automation/ssh")
    for _ in range(2):
        with pytest.raises(OpenBaoError):
            Reader(_vars(fake_openbao)).read("secrets/automation/ssh")
    assert len(fake_openbao.logins()) == 1


@pytest.mark.spec("BAO-014")
def test_host_connections_never_read_the_operator_documents(store):
    """Host Agents는 accounts를 쓰지 않는다: Operator 공개키 문서가 없어도 해석된다."""
    store["inventory/assets/host-a"]["access"]["admin_credentials"] = ["admin01", "root"]
    reads = []

    def counting(doc, required=True):
        reads.append(doc)
        return reader(store)(doc, required)

    out = host_connections(counting, "host-a", ["ssh"])
    assert out["admin"]["credential"] == "admin01" and out["admin_names"] == ["admin01", "root"]
    assert not [d for d in reads if d.startswith("inventory/operators/")]


# --- SSH 구식 알고리즘(legacy_algorithms) ------------------------------------------------------------------------------

from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_connection import (
    legacy_algorithms,
    ssh_options,
)

LEGACY = ["-o", "HostKeyAlgorithms=+ssh-rsa", "-o", "PubkeyAcceptedAlgorithms=+ssh-rsa"]


@pytest.mark.spec("BAO-017")
def test_legacy_algorithms_take_env_then_endpoint_then_inventory_then_false():
    assert legacy_algorithms("host-a", None, None, None) is False
    assert legacy_algorithms("host-a", None, None, True) is True
    assert legacy_algorithms("host-a", None, False, True) is False  # OpenBao가 인벤토리를 이긴다
    assert legacy_algorithms("host-a", {"host-a": False}, True, True) is False  # env가 OpenBao를 이긴다
    assert legacy_algorithms("host-a", {"host-b": False}, True, None) is True  # 다른 호스트의 env는 보지 않는다
    assert legacy_algorithms("host-a", {}, None, None) is False


@pytest.mark.parametrize(
    ("env", "endpoint", "inventory"),
    [
        ({"host-a": "yes"}, None, None),
        (None, "yes", None),
        (None, None, "true"),
        (None, None, 1),
        (["host-a"], None, None),
    ],
)
@pytest.mark.spec("BAO-017")
def test_a_non_bool_legacy_algorithms_value_fails_with_the_host_name(env, endpoint, inventory):
    with pytest.raises(ConnectionError_, match="host-a"):
        legacy_algorithms("host-a", env, endpoint, inventory)


@pytest.mark.spec("BAO-017")
def test_ssh_options_append_the_legacy_algorithms_after_the_proxy_command_and_are_unchanged_without_them():
    import shlex

    hops = [_hop("a", "192.0.2.21", 22, "u1")]
    assert ssh_options([], [], "192.0.2.30", 22, False) == []
    assert ssh_options([], [], "192.0.2.30", 22, True) == LEGACY
    proxy = ["-o", "ProxyCommand=" + openbao_ssh_proxy_command(hops, ["/k/1"], "192.0.2.30", 22)]
    assert ssh_options(hops, ["/k/1"], "192.0.2.30", 22, False) == proxy
    both = ssh_options(hops, ["/k/1"], "192.0.2.30", 22, True)
    assert both == proxy + LEGACY
    # 접속 인자 문자열은 같은 목록을 셸 인용으로 이은 것이다(따옴표가 깨지지 않고 되돌아온다)
    args = openbao_ssh_common_args(hops, ["/k/1"], "192.0.2.30", 22, True)
    assert shlex.split(args) == both
    assert openbao_ssh_common_args(hops, ["/k/1"], "192.0.2.30", 22) == shlex.join(proxy)  # 기본은 지금과 같다


@pytest.mark.spec("BAO-017")
def test_host_connections_resolve_legacy_algorithms_from_the_setting_and_the_final_endpoint_only(store):
    r = reader(store)
    assert host_connections(r, "host-a", ["ssh"])["legacy_algorithms"] is False  # 필드가 없으면 false
    assert host_connections(r, "host-a", ["ssh"], legacy=True)["legacy_algorithms"] is True  # 인벤토리(bool)
    store["inventory/assets/host-a/endpoints"]["ssh"]["legacy_algorithms"] = True
    assert host_connections(r, "host-a", ["ssh"], legacy=False)["legacy_algorithms"] is True  # OpenBao > 인벤토리
    assert host_connections(r, "host-a", ["ssh"], legacy_env={"host-a": False})["legacy_algorithms"] is False  # env(맵)
    assert host_connections(r, "host-a", ["ssh"], legacy_env={"host-b": False})["legacy_algorithms"] is True
    # 경유지 Endpoint의 값은 최종 호스트에 쓰지 않는다(host-c는 host-a를 경유한다)
    assert host_connections(r, "host-c", ["ssh"])["legacy_algorithms"] is False


@pytest.mark.spec("BAO-017")
def test_the_endpoint_schema_accepts_a_bool_legacy_algorithms_and_rejects_anything_else():
    ep = {"protocol": "ssh", "address": "192.0.2.11", "port": 22, "credential": "admin01"}
    for ok in (True, False):
        found = ov.validate_document("inventory/assets/host-a/endpoints", {"ssh": {**ep, "legacy_algorithms": ok}})
        assert not found, [v.format() for v in found]
    for bad in ("yes", 1, None):
        assert ov.validate_document("inventory/assets/host-a/endpoints", {"ssh": {**ep, "legacy_algorithms": bad}})
