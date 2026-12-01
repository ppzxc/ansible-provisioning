"""CI 샤딩: TEST_SHARD="<번호>/<전체>"가 테스트를 빠짐없이, 겹치지 않게 나눈다."""

from __future__ import annotations

import pytest
from conftest import parse_shard, shard_index

NODEIDS = [f"tests/test_x.py::test_{n}" for n in range(200)]


def test_every_test_lands_in_exactly_one_shard() -> None:
    total = 6
    owners = [shard_index(nodeid, total) for nodeid in NODEIDS]
    assert all(1 <= owner <= total for owner in owners)
    assert {shard_index(nodeid, total) for nodeid in NODEIDS} == set(range(1, total + 1))


def test_shard_assignment_is_stable_across_calls() -> None:
    assert [shard_index(n, 4) for n in NODEIDS] == [shard_index(n, 4) for n in NODEIDS]


def test_parse_shard_accepts_index_over_total() -> None:
    assert parse_shard("2/6") == (2, 6)


@pytest.mark.parametrize("bad", ["0/6", "7/6", "x/6", "3", "1/0"])
def test_parse_shard_rejects_out_of_range_values(bad: str) -> None:
    with pytest.raises(SystemExit):
        parse_shard(bad)
