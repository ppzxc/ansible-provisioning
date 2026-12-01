"""CI 샤딩: TEST_SHARD="<번호>/<전체>"(예: "2/6")이면 그 몫의 테스트만 수집한다.

nodeid의 crc32로 나누므로 xdist 워커마다 따로 수집해도 결과가 같다. `xdist_group`이 있으면 그룹 이름으로 나눠 같은
그룹이 한 샤드에 모인다. 환경 변수가 없으면 아무것도 하지 않는다.
"""

from __future__ import annotations

import os
import zlib

import pytest


def parse_shard(spec: str) -> tuple[int, int]:
    """ "2/6" → (2, 6). 형식이 틀리거나 번호가 1 이상 전체 이하가 아니면 SystemExit."""
    try:
        index, total = (int(part) for part in spec.split("/"))
    except ValueError:
        raise SystemExit(f"TEST_SHARD={spec!r}: '<번호>/<전체>' 형식이어야 한다") from None
    if not 1 <= index <= total:
        raise SystemExit(f"TEST_SHARD={spec!r}: 번호는 1 이상 전체 이하여야 한다")
    return index, total


def shard_index(key: str, total: int) -> int:
    """key가 속하는 샤드 번호(1부터)."""
    return zlib.crc32(key.encode()) % total + 1


def _shard_key(item: pytest.Item) -> str:
    group = item.get_closest_marker("xdist_group")
    name = (group.args[0] if group.args else group.kwargs.get("name")) if group else None
    return f"group:{name}" if name else item.nodeid


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    spec = os.environ.get("TEST_SHARD")
    if not spec:
        return
    index, total = parse_shard(spec)
    keep = [item for item in items if shard_index(_shard_key(item), total) == index]
    config.hook.pytest_deselected(items=[item for item in items if item not in keep])
    items[:] = keep
