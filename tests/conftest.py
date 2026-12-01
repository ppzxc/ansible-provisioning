"""테스트 수집 훅과 공용 fixture.

1. 자동 slow 표시: `ansible-playbook`을 실제로 실행하는 테스트는 손으로 marker를 달지 않아도 `slow`가 된다. 모듈 소스를
   AST로 읽어 "ansible-playbook" 문자열을 쓰는 함수를 찾고, 그 함수를 (헬퍼·fixture 호출로) 직접·간접 참조하는 테스트를
   표시한다. 커밋 hook은 `pytest -m "not slow"`만 돌린다. session 범위 fixture만 거쳐 ansible을 실행하는 테스트는
   표시하지 않는다(세션당 한 번이라 hook 비용이 작다).
2. CI 샤딩: TEST_SHARD="<번호>/<전체>"(예: "2/6")이면 그 몫의 테스트만 수집한다. nodeid의 crc32로 나누므로 xdist 워커마다
   따로 수집해도 같은 결과가 나온다. `xdist_group`이 있으면 그룹 이름으로 나눠 같은 그룹이 한 샤드에 모인다.
3. fake_openbao: 공용 가짜 OpenBao(네임스페이스 infra, AppRole, index.yml·스키마 검사 켬, 기본 fixture 적재).
"""

import ast
import os
import zlib
from functools import cache

import pytest

RUNNER = "ansible-playbook"


@cache
def _parse(path):
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read(), path)


def _is_session_fixture(fn):
    """`@pytest.fixture(scope="session")` 데코레이터가 붙은 함수인가."""
    for deco in getattr(fn, "decorator_list", ()):
        if isinstance(deco, ast.Call) and getattr(deco.func, "attr", getattr(deco.func, "id", None)) == "fixture":
            if any(
                k.arg == "scope" and isinstance(k.value, ast.Constant) and k.value.value == "session"
                for k in deco.keywords
            ):
                return True
    return False


def _sibling(path, module):
    """같은 디렉터리의 테스트 모듈 파일 경로(없으면 None)."""
    if module == "conftest":  # 이 파일 자체는 분류 대상이 아니다(RUNNER 상수 때문에 모든 import한 테스트가 slow가 된다)
        return None
    candidate = os.path.join(os.path.dirname(path), module + ".py")
    return candidate if os.path.exists(candidate) else None


@cache
def _slow_functions(path):
    """모듈에서 ansible-playbook을 (간접적으로) 실행하는 최상위 함수 이름 집합.

    같은 디렉터리의 다른 테스트 모듈을 `import x as y`/`from x import f`로 쓰는 경우도 따라간다(순환 import 없음 가정).
    """
    tree = _parse(path)
    funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    aliases, imported = {}, {}  # 별칭 -> 모듈 경로 / 이름 -> (모듈 경로, 원래 이름)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if target := _sibling(path, a.name):
                    aliases[a.asname or a.name] = target
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if target := _sibling(path, node.module):
                for a in node.names:
                    imported[a.asname or a.name] = (target, a.name)
    # `_play = el7._play`, `a, b = el7.a, el7.b` 같은 모듈 수준 별칭도 함수처럼 다룬다.
    units = [(fn.name, fn, [a.arg for a in fn.args.args + fn.args.kwonlyargs]) for fn in funcs]
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
            if isinstance(target, ast.Name):
                units.append((target.id, value, []))
            elif isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple) and len(target.elts) == len(value.elts):
                units += [(t.id, v, []) for t, v in zip(target.elts, value.elts) if isinstance(t, ast.Name)]
    session_fixtures = {fn.name for fn in funcs if _is_session_fixture(fn)}  # 세션당 한 번이라 slow 전파의 경계다
    direct, refs = set(), {}
    for unit_name, fn, args in units:
        names = set(args)  # fixture 이름은 인자로 들어온다
        external = False
        for node in ast.walk(fn):
            if isinstance(node, ast.Constant) and node.value == RUNNER:
                direct.add(unit_name)
            elif isinstance(node, ast.Name):
                names.add(node.id)
                if node.id in imported and imported[node.id][1] in _slow_functions(imported[node.id][0]):
                    external = True
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
                if node.attr in _slow_functions(aliases[node.value.id]):
                    external = True
        if external:
            direct.add(unit_name)
        refs[unit_name] = names
    slow = direct - session_fixtures
    changed = True
    while changed:
        changed = False
        for name, used in refs.items():
            if name not in slow and name not in session_fixtures and used & slow:
                slow.add(name)
                changed = True
    return frozenset(slow)


def _mark_slow(items):
    for item in items:
        func = getattr(item, "function", None)
        if func is None or item.get_closest_marker("slow"):
            continue
        path = str(item.path)
        used = {func.__name__, *getattr(item, "fixturenames", ())}
        if used & _slow_functions(path):
            item.add_marker(pytest.mark.slow)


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


def pytest_collection_modifyitems(config, items):
    _mark_slow(items)
    spec = os.environ.get("TEST_SHARD")
    if not spec:
        return
    index, total = parse_shard(spec)
    keep = [item for item in items if shard_index(_shard_key(item), total) == index]
    config.hook.pytest_deselected(items=[item for item in items if item not in keep])
    items[:] = keep


@pytest.fixture
def fake_openbao():
    """공용 가짜 OpenBao. 테스트가 끝날 때 `index.yml` 밖 요청이 있었으면 실패시킨다."""
    from openbao_fake import NAMESPACE, FakeOpenBao

    with FakeOpenBao.with_schemas(namespace=NAMESPACE, approle=True) as fake:
        yield fake
        assert fake.violations == [], f"index.yml 밖 문서를 요청했다: {fake.violations}"
