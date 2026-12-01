#!/usr/bin/env python3
"""RAID·시각 동기 수집기 배포물 골든 렌더러(cron·logrotate 템플릿, 스크립트 해시, 태스크별 파일 권한).

* 골든 생성(기준): infra-automation을 고정 SHA(68f1421cae06)에서 읽는다.
      IA_PATH=/path/to/infra-automation uv run python scripts/golden/render_host_status.py tests/golden/host_status
  템플릿은 IA 롤 기본값으로 렌더링한 결과이고, 가명 치환은 필요 없었다(IA 출력과 바이트까지 같다).
* 대상 쪽: tests/test_host_status_deploy.py가 `collect()`로 이 컬렉션 롤을 같은 방식으로 읽어 비교한다.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import jinja2
import yaml

ROOT = Path(__file__).resolve().parents[2]
ROLE = ROOT / "collections" / "ansible_collections" / "ppzxc" / "provisioning" / "roles" / "monitoring"
TEMPLATES = tuple(f"host-agents-{c}.{k}.j2" for c in ("raid-status", "time-sync") for k in ("cron", "logrotate"))
SCRIPTS = ("host-agents-raid-status.sh", "host-agents-time-sync.sh")
TASK_FILES = ("raid_status.yml", "time_sync.yml")
TASK_ID = "[MON-2"


def _flat(items: list[dict[str, Any]]) -> Any:
    for t in items:
        yield t
        yield from _flat(t.get("block", []))


def collect(role_dir: Path) -> dict[str, Any]:
    """role_dir에서 골든이 되는 값을 모은다: 렌더링한 템플릿, 스크립트 sha256, ID가 붙은 태스크의 모듈·파일 속성."""
    defaults = yaml.safe_load((role_dir / "defaults" / "main.yml").read_text(encoding="utf-8"))
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(role_dir / "templates")), undefined=jinja2.StrictUndefined
    )
    out: dict[str, Any] = {
        "templates": {n: env.get_template(n).render(**defaults) for n in TEMPLATES},
        "scripts": {n: hashlib.sha256((role_dir / "files" / n).read_bytes()).hexdigest() for n in SCRIPTS},
        "modes": {},
    }
    for fname in TASK_FILES:
        for t in _flat(yaml.safe_load((role_dir / "tasks" / fname).read_text(encoding="utf-8"))):
            if not t.get("name", "").startswith(TASK_ID):
                continue
            tid = t["name"][1 : t["name"].index("]")]
            # import_role 태스크(raw 업로드)는 vars의 _raw_* 에 같은 속성이 있다. 모듈 태스크는 모듈 인자에 있다.
            args = next((v for k, v in t.items() if k.startswith("ansible.builtin.") and isinstance(v, dict)), {})
            src = t.get("vars", args)
            out["modes"][tid] = {
                k: str(src[k])
                for k in ("mode", "owner", "group", "state", "_raw_mode", "_raw_owner", "_raw_group")
                if k in src
            }
    return out


def main() -> int:
    if len(sys.argv) != 2 or "IA_PATH" not in os.environ:
        print("usage: IA_PATH=<infra-automation> render_host_status.py <out-dir>", file=sys.stderr)
        return 2
    data = collect(Path(os.environ["IA_PATH"]).resolve() / "roles" / "monitoring")
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for name, text in data["templates"].items():
        (out / name.removesuffix(".j2")).write_text(text, encoding="utf-8")
    (out / "files_and_modes.json").write_text(
        json.dumps({"scripts": data["scripts"], "modes": data["modes"]}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
