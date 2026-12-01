"""Service Address Pin 순수 규칙: 사전 검증(이름·주소)과 도달 확인 대상 계산."""

import pytest
from ansible_collections.ppzxc.provisioning.plugins.module_utils.service_address_pin import pin_errors, probe_targets

SERVICES = {
    "openobserve": {"url": "https://o2.example.test"},
    "rustfs": {"url": "https://s3.example.test:9000/base", "region": "r"},
}


@pytest.mark.spec("PIN-001")
def test_empty_or_valid_pins_have_no_errors():
    assert pin_errors([], SERVICES) == []
    pins = [{"name": "o2.example.test", "address": "192.0.2.10"}, {"name": "S3.Example.Test", "address": "2001:db8::1"}]
    assert pin_errors(pins, SERVICES) == []


@pytest.mark.spec("PIN-002")
def test_a_name_that_is_not_a_service_url_host_is_refused():
    errors = pin_errors([{"name": "evil.example.test", "address": "192.0.2.10"}], SERVICES)
    assert len(errors) == 1 and "evil.example.test" in errors[0]


@pytest.mark.spec("PIN-003")
@pytest.mark.parametrize("address", ["o2.example.test", "192.0.2.256", "192.0.2.1 evil", "fe80::1%eth0", "", None, 7])
def test_an_address_that_is_not_an_ip_literal_is_refused(address):
    errors = pin_errors([{"name": "o2.example.test", "address": address}], SERVICES)
    assert len(errors) == 1 and "address" in errors[0]


@pytest.mark.spec("PIN-004")
@pytest.mark.parametrize(
    "pins",
    [
        "o2.example.test",
        {"name": "o2.example.test"},
        ["x"],
        [{"name": "o2.example.test", "address": "192.0.2.1", "z": 1}],
    ],
)
def test_malformed_pin_declarations_are_refused(pins):
    assert pin_errors(pins, SERVICES)


@pytest.mark.spec("PIN-005")
def test_one_name_cannot_point_at_two_addresses():
    pins = [{"name": "o2.example.test", "address": "192.0.2.1"}, {"name": "O2.example.test", "address": "192.0.2.2"}]
    assert pin_errors(pins, SERVICES)


@pytest.mark.spec("PIN-006")
def test_probe_targets_pin_name_port_and_address_of_each_matching_service_url():
    pins = [{"name": "s3.example.test", "address": "2001:db8::1"}, {"name": "o2.example.test", "address": "192.0.2.10"}]
    assert probe_targets(pins, SERVICES) == [
        {"url": "https://s3.example.test:9000/", "resolve": "s3.example.test:9000:[2001:db8::1]"},
        {"url": "https://o2.example.test/", "resolve": "o2.example.test:443:192.0.2.10"},
    ]


B, E = "# BEGIN ppzxc.provisioning service-address-pin", "# END ppzxc.provisioning service-address-pin"
PINS = [{"name": "o2.example.test", "address": "192.0.2.10"}, {"name": "s3.example.test", "address": "2001:db8::1"}]
BLOCK = f"{B}\n192.0.2.10 o2.example.test\n2001:db8::1 s3.example.test\n{E}\n"


@pytest.mark.spec("PIN-007")
def test_hosts_content_appends_replaces_and_removes_the_one_marked_block():
    from ansible_collections.ppzxc.provisioning.plugins.module_utils.service_address_pin import hosts_content

    base = "127.0.0.1 localhost\n"
    assert hosts_content(base, PINS) == base + BLOCK  # blockinfile: append at the end
    assert hosts_content(base + BLOCK, PINS) == base + BLOCK  # same block: byte-identical
    old = f"{B}\n192.0.2.99 o2.example.test\n{E}\n"
    assert hosts_content(f"a\n{old}z\n", PINS) == f"a\n{BLOCK}z\n"  # replaced in place
    assert hosts_content(f"a\n{BLOCK}z\n", []) == "a\nz\n"  # removed
    assert hosts_content(base, []) == base  # no block, no pin: untouched
    assert hosts_content("no newline", PINS) == "no newline\n" + BLOCK
    with pytest.raises(ValueError):
        hosts_content(None, PINS)  # unreadable hosts file with a declaration
