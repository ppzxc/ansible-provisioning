"""Host Agents 대상 해석기(Spec #23 / Ticket-1): 호스트별 enabled·tcpcheck을 env > OpenBao Asset 문서 > 인벤토리로 정한다.

순수 함수(`resolve_roster`, `select_targets`)와 OpenBao를 읽는 lookup(`host_agents_roster`)을 가짜 OpenBao로 본다.
"""

import openbao_validation as ov
import pytest
from ansible.errors import AnsibleError
from ansible_collections.ppzxc.provisioning.plugins.lookup import host_agents_roster as lookup_mod
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_roster import (
    RosterError,
    asset_names,
    resolve_roster,
    select_targets,
)
from ansible_collections.ppzxc.provisioning.plugins.module_utils.openbao_reader import Reader


def _doc(**host_agents):
    return {"description": "Fake host", "host_agents": host_agents}


def _hosts(docs=None, *, env=None, servers=(), excluded=(), tcpcheck_excluded=(), env_tcpcheck_excluded=(), names=None):
    out = resolve_roster(
        names if names is not None else sorted(set(docs or {}) | set(servers) | set(excluded)),
        docs or {},
        env=env,
        servers=servers,
        excluded=excluded,
        tcpcheck_excluded=tcpcheck_excluded,
        env_tcpcheck_excluded=env_tcpcheck_excluded,
    )
    return out["hosts"]


# --- 대상 여부(enabled) ----------------------------------------------------------------------------------------------


@pytest.mark.spec("HAG-005")
def test_a_document_with_enabled_true_or_false_is_followed_and_no_object_falls_back_to_the_inventory_rule():
    docs = {"host-a": _doc(enabled=True), "host-b": _doc(enabled=False), "host-c": {"description": "no host_agents"}}
    hosts = _hosts(
        docs, servers=["host-c", "host-d"], excluded=["host-d"], names=["host-a", "host-b", "host-c", "host-d"]
    )
    assert {n: h["enabled"] for n, h in hosts.items()} == {
        "host-a": True,
        "host-b": False,
        "host-c": True,  # 객체 없음 → servers 중 제외가 아닌 것
        "host-d": False,  # 객체 없음 → 제외 그룹
    }
    assert {n: h["enabled_source"] for n, h in hosts.items()} == {
        "host-a": "openbao",
        "host-b": "openbao",
        "host-c": "inventory",
        "host-d": "inventory",
    }


@pytest.mark.spec("HAG-005")
def test_a_host_outside_servers_without_a_document_is_not_enabled():
    assert _hosts({}, names=["host-x"])["host-x"]["enabled"] is False


# --- 우선순위 --------------------------------------------------------------------------------------------------------


@pytest.mark.spec("HAG-006")
def test_openbao_beats_the_inventory_and_env_beats_openbao_per_host_and_per_field():
    docs = {"host-a": _doc(enabled=True, tcpcheck=False), "host-b": _doc(enabled=False)}
    hosts = _hosts(
        docs,
        servers=["host-a", "host-b", "host-c"],
        excluded=["host-a"],  # 인벤토리는 제외지만 OpenBao enabled:true가 이긴다
        env={"host-b": {"enabled": True}, "host-c": {"enabled": False, "tcpcheck": False}},
    )
    assert hosts["host-a"]["enabled"] is True and hosts["host-a"]["enabled_source"] == "openbao"
    assert hosts["host-b"]["enabled"] is True and hosts["host-b"]["enabled_source"] == "env"  # env가 OpenBao를 이긴다
    assert hosts["host-c"]["enabled"] is False and hosts["host-c"]["enabled_source"] == "env"
    # 필드별: host-b는 enabled만 env로 덮었으니 tcpcheck은 아래 층(기본 true)이다
    assert hosts["host-b"]["tcpcheck"] is True and hosts["host-b"]["tcpcheck_source"] == "default"
    assert hosts["host-a"]["tcpcheck"] is False and hosts["host-a"]["tcpcheck_source"] == "openbao"
    assert hosts["host-c"]["tcpcheck"] is False and hosts["host-c"]["tcpcheck_source"] == "env"


@pytest.mark.spec("HAG-006")
def test_tcpcheck_defaults_to_true_and_the_old_inventory_group_and_the_extra_variable_still_mean_false():
    docs = {"host-a": _doc(enabled=True), "host-b": _doc(enabled=True, tcpcheck=True)}
    hosts = _hosts(
        docs,
        servers=["host-c", "host-d", "host-e"],
        tcpcheck_excluded=["host-c", "host-b"],  # 인벤토리 그룹: 문서가 없는 호스트에만 닿는다(OpenBao가 이긴다)
        env_tcpcheck_excluded=["host-d"],  # 기존 변수 host_agents_tcpcheck_excluded = env 층의 tcpcheck:false
    )
    tcp = {n: (h["tcpcheck"], h["tcpcheck_source"]) for n, h in hosts.items()}
    assert tcp["host-a"] == (True, "default")
    assert tcp["host-b"] == (True, "openbao")
    assert tcp["host-c"] == (False, "inventory")
    assert tcp["host-d"] == (False, "env")
    assert tcp["host-e"] == (True, "default")


# --- 검증 ------------------------------------------------------------------------------------------------------------


@pytest.mark.spec("HAG-007")
@pytest.mark.parametrize(
    "bad",
    [
        {"host_agents": "yes"},
        {"host_agents": {}},
        {"host_agents": {"enabled": "true"}},
        {"host_agents": {"enabled": True, "tcpcheck": "no"}},
    ],
)
def test_a_malformed_host_agents_object_fails_naming_the_host(bad):
    with pytest.raises(RosterError) as err:
        _hosts({"host-a": {"description": "x", **bad}, "host-b": _doc(enabled=True)})
    assert "host-a" in str(err.value) and "host-b" not in str(err.value)


@pytest.mark.spec("HAG-007")
def test_a_malformed_env_override_fails_too():
    with pytest.raises(RosterError, match="host-a"):
        _hosts({}, names=["host-a"], env={"host-a": {"enabled": "yes"}})


# --- 대상 선택(target_hosts 토큰) ------------------------------------------------------------------------------------


@pytest.mark.spec("HAG-001")
def test_tokens_are_host_names_group_names_or_all_and_only_enabled_hosts_are_selected():
    docs = {"host-a": _doc(enabled=True), "host-b": _doc(enabled=False), "host-e": _doc(enabled=True)}
    hosts = _hosts(docs, servers=["host-a", "host-b", "host-c"], names=["host-a", "host-b", "host-c", "host-e"])
    groups = {"servers": ["host-a", "host-b", "host-c"]}
    assert select_targets(["host-a", "host-b"], groups, hosts) == (["host-a"], ["host-b"])
    assert select_targets(["servers"], groups, hosts) == (["host-a", "host-c"], ["host-b"])
    assert select_targets(["all"], groups, hosts) == (["host-a", "host-c", "host-e"], ["host-b"])
    # 인벤토리에 없고 OpenBao에만 있는 호스트도 이름으로 고르면 대상이다
    assert select_targets(["host-e", "host-zz"], groups, hosts) == (["host-e"], ["host-zz"])


# --- OpenBao 읽기(lookup) --------------------------------------------------------------------------------------------


def _run(fake, terms, **kwargs):
    reader_vars = {"vault_addr": fake.url, "vault_role_id": "fake-role", "vault_secret_id": "fake-secret"}
    lk = lookup_mod.LookupModule()
    return lk.run(terms, variables=reader_vars, **kwargs)[0]


@pytest.mark.spec("HAG-008")
def test_the_lookup_lists_the_assets_reads_each_document_once_and_ignores_folder_entries(fake_openbao):
    fake_openbao.set("inventory", "assets/host-a", _doc(enabled=True))
    fake_openbao.set("inventory", "assets/host-b", _doc(enabled=False))
    fake_openbao.set(
        "inventory", "assets/host-b/endpoints", fake_openbao.get("inventory", "assets/host-a/endpoints")[0]
    )
    out = _run(fake_openbao, ["all"], openbao=True, groups={}, servers=[], excluded=[])
    assert out["targets"] == ["host-a"] and "host-b" in out["skipped"]
    assert any(
        r.path.startswith("/v1/inventory/metadata/assets") and "list=true" in r.path for r in fake_openbao.requests
    )
    docs = [r.doc for r in fake_openbao.reads() if r.doc]
    assert docs.count("assets/host-a") == 1 and docs.count("assets/host-b") == 1
    assert not [d for d in docs if d.endswith("/endpoints")]  # 폴더 항목의 하위 문서는 읽지 않는다


@pytest.mark.spec("HAG-008")
def test_an_asset_without_a_host_agents_object_follows_the_inventory_rule_in_openbao_mode(fake_openbao):
    # 기본 fixture의 host-a에는 host_agents가 없다
    out = _run(fake_openbao, ["all"], openbao=True, groups={"servers": ["host-a"]}, servers=["host-a"], excluded=[])
    assert out["targets"] == ["host-a"] and out["hosts"]["host-a"]["enabled_source"] == "inventory"


@pytest.mark.spec("HAG-008")
def test_local_mode_does_not_touch_openbao(fake_openbao):
    out = _run(
        fake_openbao, ["servers"], openbao=False, groups={"servers": ["host-a"]}, servers=["host-a"], excluded=[]
    )
    assert out["targets"] == ["host-a"]
    assert fake_openbao.requests == []


@pytest.mark.spec("HAG-008")
def test_the_reader_lists_keys_of_a_mount_prefix_with_the_kv_v2_metadata_endpoint(fake_openbao):
    keys = Reader({"vault_addr": fake_openbao.url, "vault_role_id": "r", "vault_secret_id": "s"}).list_keys(
        "inventory", "assets"
    )
    assert "host-a" in keys and "host-a/" in keys  # KV v2 목록은 문서와 폴더를 따로 낸다


@pytest.mark.spec("HAG-008")
def test_folder_only_entries_are_not_candidates():
    assert asset_names(["host-a", "host-a/", "folder-only/", "host-b"]) == ["host-a", "host-b"]


@pytest.mark.spec("HAG-008")
def test_the_reader_lists_from_the_fixture_without_network():
    fixture = {"inventory/assets/host-a": {}, "inventory/assets/host-a/endpoints": {}, "inventory/assets/host-b": {}}
    keys = Reader({"openbao_fixture": fixture}).list_keys("inventory", "assets")
    assert sorted(keys) == ["host-a", "host-a/", "host-b"]


@pytest.mark.spec("HAG-008")
def test_a_forbidden_list_fails_with_the_path_and_status(fake_openbao):
    fake_openbao.raw("LIST", "inventory/metadata/assets", {"errors": ["permission denied"]}, status=403)
    with pytest.raises(AnsibleError, match="403"):
        _run(fake_openbao, ["all"], openbao=True, groups={}, servers=[], excluded=[])


# --- 검사 호스트(o2_health_checker) -----------------------------------------------------------------------------------


def _checker(docs=None, *, env=None, checker="", names=("host-a", "host-b", "host-c")):
    return resolve_roster(list(names), docs or {}, env=env, servers=list(names), checker=checker)


@pytest.mark.spec("HAG-010")
def test_openbao_o2_health_checker_beats_the_inventory_variable():
    docs = {"host-a": _doc(enabled=True, o2_health_checker=True)}
    out = _checker(docs, checker="host-a")
    assert out["checker"] == "host-a" and out["hosts"]["host-a"]["o2_health_checker_source"] == "openbao"
    # 인벤토리가 다른 호스트(host-b)를 가리키면 OpenBao false가 그 호스트를 끈다(아래 테스트)


@pytest.mark.spec("HAG-010")
def test_openbao_false_beats_the_inventory_variable_naming_the_same_host():
    docs = {"host-a": _doc(enabled=True, o2_health_checker=True), "host-b": _doc(enabled=True, o2_health_checker=False)}
    out = _checker(docs, checker="host-b")
    assert out["checker"] == "host-a"
    assert out["hosts"]["host-b"]["o2_health_checker"] is False
    assert out["hosts"]["host-b"]["o2_health_checker_source"] == "openbao"


@pytest.mark.spec("HAG-010")
def test_env_beats_openbao_and_the_inventory_per_host_and_per_field():
    docs = {"host-a": _doc(enabled=True, o2_health_checker=True)}
    env = {"host-a": {"o2_health_checker": False}, "host-c": {"o2_health_checker": True}}
    out = _checker(docs, env=env, checker="host-a")  # host-a: env false가 OpenBao true와 인벤토리를 이긴다
    hosts = out["hosts"]
    assert out["checker"] == "host-c" and hosts["host-c"]["o2_health_checker_source"] == "env"
    assert hosts["host-a"]["o2_health_checker"] is False and hosts["host-a"]["o2_health_checker_source"] == "env"
    assert hosts["host-a"]["enabled"] is True and hosts["host-a"]["enabled_source"] == "openbao"  # 필드별


@pytest.mark.spec("HAG-010")
def test_env_false_on_the_inventory_checker_leaves_no_checker():
    out = _checker(env={"host-b": {"o2_health_checker": False}}, checker="host-b")
    assert out["checker"] == ""


@pytest.mark.spec("HAG-010")
def test_without_a_document_value_the_inventory_variable_decides_and_no_layer_means_no_checker():
    out = _checker({"host-a": _doc(enabled=True)}, checker="host-b")
    assert out["checker"] == "host-b" and out["hosts"]["host-b"]["o2_health_checker_source"] == "inventory"
    out = _checker({"host-a": _doc(enabled=True)})
    assert out["checker"] == ""
    assert {h["o2_health_checker"] for h in out["hosts"].values()} == {False}
    assert {h["o2_health_checker_source"] for h in out["hosts"].values()} == {"default"}


@pytest.mark.spec("HAG-011")
def test_two_or_more_checkers_fail_naming_the_hosts():
    docs = {"host-a": _doc(enabled=True, o2_health_checker=True)}
    with pytest.raises(RosterError) as err:
        _checker(docs, env={"host-c": {"o2_health_checker": True}})
    assert "host-a" in str(err.value) and "host-c" in str(err.value) and "host-b" not in str(err.value)
    # 층은 호스트별이다: 인벤토리가 가리킨 호스트(문서에 값 없음)도 true로 남아 둘이 된다
    with pytest.raises(RosterError, match="host-a.*host-b"):
        _checker(docs, checker="host-b")


@pytest.mark.spec("HAG-011")
def test_a_checker_that_is_not_enabled_fails_naming_the_host():
    """enabled:false인 호스트는 대상이 아니라 tcp_check·헬스 타이머가 조용히 사라진다. 모순이라 실패시킨다."""
    docs = {"host-a": _doc(enabled=False, o2_health_checker=True)}
    with pytest.raises(RosterError, match="host-a") as err:
        _checker(docs)
    assert "enabled" in str(err.value)


@pytest.mark.spec("HAG-011")
@pytest.mark.parametrize(
    ("docs", "env"),
    [
        ({"host-a": _doc(enabled=True, o2_health_checker="yes")}, None),
        ({}, {"host-a": {"o2_health_checker": "yes"}}),
    ],
)
def test_a_non_bool_o2_health_checker_fails_naming_the_host(docs, env):
    with pytest.raises(RosterError) as err:
        _checker(docs, env=env)
    assert "host-a" in str(err.value) and "o2_health_checker" in str(err.value)


@pytest.mark.spec("HAG-010")
def test_the_lookup_returns_the_checker_in_local_mode_by_env_then_inventory(fake_openbao):
    out = _run(fake_openbao, ["servers"], groups={"servers": ["host-a"]}, servers=["host-a"], checker="host-a")
    assert out["checker"] == "host-a"
    env = {"host-a": {"o2_health_checker": False}, "host-z": {"o2_health_checker": True}}
    out = _run(fake_openbao, ["host-a"], servers=["host-a", "host-z"], checker="host-a", env=env)
    assert (
        out["checker"] == "host-z"
    )  # env 층은 로컬 모드에서도 인벤토리를 이긴다(대상이 아닌 호스트라도 enabled면 된다)
    assert fake_openbao.requests == []


@pytest.mark.spec("HAG-010")
def test_the_lookup_returns_the_checker_from_openbao(fake_openbao):
    fake_openbao.set("inventory", "assets/host-b", _doc(enabled=True, o2_health_checker=True))
    out = _run(fake_openbao, ["all"], openbao=True, servers=["host-a"])
    assert out["checker"] == "host-b" and out["hosts"]["host-b"]["o2_health_checker_source"] == "openbao"


@pytest.mark.spec("HAG-011")
def test_the_asset_schema_accepts_a_bool_o2_health_checker_and_rejects_others():
    base = {"description": "Fake host", "type": "server"}
    for value in (True, False):
        doc = {**base, "host_agents": {"enabled": True, "o2_health_checker": value}}
        assert not ov.validate_document("inventory/assets/host-a", doc), value
    for value in ("yes", 1, None):
        doc = {**base, "host_agents": {"enabled": True, "o2_health_checker": value}}
        assert ov.validate_document("inventory/assets/host-a", doc), value


@pytest.mark.spec("HAG-007")
def test_the_asset_schema_accepts_host_agents_and_requires_enabled():
    base = {"description": "Fake host", "type": "server"}
    ok = ov.validate_document("inventory/assets/host-a", {**base, "host_agents": {"enabled": True, "tcpcheck": False}})
    assert not ok, [v.format() for v in ok]
    for bad in ({}, {"tcpcheck": True}, {"enabled": "yes"}, {"enabled": True, "extra": 1}):
        assert ov.validate_document("inventory/assets/host-a", {**base, "host_agents": bad}), bad
