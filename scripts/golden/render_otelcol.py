#!/usr/bin/env python3
"""otelcol 설정 골든 렌더러.

같은 가명 입력(tests/golden/cases.json)을 롤의 템플릿으로 렌더링해 케이스별 디렉터리에 쓴다.

* 골든 생성(기준): infra-automation을 고정 SHA(68f1421cae06)에서 렌더링한다.
      IA_PATH=/path/to/infra-automation uv run python scripts/golden/render_otelcol.py tests/golden/otelcol
* 대상 렌더링: tests/test_otelcol_golden.py가 `render_role()`로 이 컬렉션 롤을 렌더링해 바이트 비교한다.
  이 컬렉션 롤에서 먼저 바뀐 규칙(APISIX 인그레스 잡음 규칙)이 든 골든은 `render_role()`로 갱신한다.

골든을 바꿀 때는 커밋 메시지에 이유를 적는다.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "tests" / "golden" / "cases.json"
ROLE = ROOT / "collections" / "ansible_collections" / "ppzxc" / "provisioning" / "roles" / "monitoring"


def load_cases() -> dict[str, dict[str, Any]]:
    """케이스 이름 -> 변수. 케이스는 base 위에 얕게(최상위 키 단위) 덮어쓴다."""
    doc = json.loads(CASES.read_text(encoding="utf-8"))
    return {name: {**doc["base"], **over} for name, over in doc["cases"].items()}


def render_role(role_dir: Path, out_dir: Path, *, cwd: Path, env: dict[str, str] | None = None) -> None:
    """role_dir의 기본값·고정값·템플릿으로 모든 케이스를 out_dir/<case>/에 렌더링한다(ansible-playbook 한 번)."""
    base = yaml.safe_load((role_dir / "defaults" / "main.yml").read_text(encoding="utf-8"))
    base.update(yaml.safe_load((role_dir / "vars" / "main.yml").read_text(encoding="utf-8")))
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        plays: list[dict[str, Any]] = []
        for name, over in load_cases().items():
            (tmp / f"{name}.vars.yml").write_text(yaml.safe_dump({**base, **over}), encoding="utf-8")
            (out_dir / name).mkdir(parents=True, exist_ok=True)
            plays.append(
                {
                    "name": name,
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars_files": [str(tmp / f"{name}.vars.yml")],
                    "tasks": [
                        {
                            "ansible.builtin.template": {
                                "src": str(role_dir / "templates" / f"{src}.j2"),
                                "dest": str(out_dir / name / dest),
                            }
                        }
                        for src, dest in (("otelcol-contrib.yaml", "config.yaml"), ("secrets.env", "secrets.env"))
                    ],
                }
            )
        playbook = tmp / "render.yml"
        playbook.write_text(yaml.safe_dump(plays), encoding="utf-8")
        res = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", str(playbook)],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            cwd=cwd,
            timeout=300,
            env={**os.environ, "ANSIBLE_NOCOLOR": "1", **(env or {})},
            check=False,
        )
    if res.returncode != 0:
        raise RuntimeError(res.stdout + res.stderr)


def main() -> int:
    if len(sys.argv) != 2 or "IA_PATH" not in os.environ:
        print("usage: IA_PATH=<infra-automation> render_otelcol.py <out-dir>", file=sys.stderr)
        return 2
    ia = Path(os.environ["IA_PATH"]).resolve()
    out = Path(sys.argv[1]).resolve()
    shutil.rmtree(out, ignore_errors=True)
    render_role(ia / "roles" / "monitoring", out, cwd=ia, env={"ANSIBLE_FILTER_PLUGINS": str(ia / "filter_plugins")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
