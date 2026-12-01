"""버킷 이름 규칙은 한 곳(host_agents_valid_bucket)이고 입력 검증도 같은 규칙을 쓴다."""

import pytest
from ansible_collections.ppzxc.provisioning.plugins.filter.host_agents import FilterModule

_f = FilterModule().filters()
valid_bucket = _f["host_agents_valid_bucket"]
resolve_inputs = _f["host_agents_resolve_inputs"]


@pytest.mark.parametrize(
    "value, ok",
    [
        ("backup-prod-host-a", True),
        ("12345678", True),
        ("ab", False),
        ("Bad_Name", False),
        ("good-bucket\n", False),
        (12345678, False),
        (["a-b"], False),
        ("-abc", False),
    ],
)
def test_the_one_bucket_rule_filter(value, ok):
    assert valid_bucket(value) is ok


def test_a_bucket_with_a_trailing_newline_is_an_input_error():
    secrets = {
        "ingest_token": "t",
        "rustfs_access_key": "a",
        "rustfs_secret_key": "s",
        "restic_password": "p",
    }
    res = resolve_inputs({"backup": {"bucket": "good-bucket\n"}}, secrets, [], [], ["/etc"], "p")
    assert res["errors"] and res["backup_bucket"] == ""
