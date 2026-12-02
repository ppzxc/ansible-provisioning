"""호스트별 설정의 우선순위 규칙 한 곳: env > OpenBao > 인벤토리, 마지막은 기본값(docs/adr/0007-*)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def first_set(layers: Sequence[tuple[str, Any]], last: tuple[str, Any]) -> tuple[Any, str]:
    """위 층부터 값이 있는(None이 아닌) 첫 층의 (값, 출처). 없으면 ``last``."""
    source, value = next(((s, v) for s, v in layers if v is not None), last)
    return value, source
