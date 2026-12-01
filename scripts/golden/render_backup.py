#!/usr/bin/env python3
"""백업(resticprofile 설정·일정) 골든 렌더러.

같은 가명 입력(tests/golden/backup_cases.json)을 롤의 템플릿으로 렌더링해 케이스별 디렉터리에 쓴다.

* 골든 생성(기준): infra-automation을 고정 SHA(68f1421cae06)에서 렌더링한다.
      IA_PATH=/path/to/infra-automation uv run python scripts/golden/render_backup.py tests/golden/backup
* 대상 렌더링: tests/test_backup_golden.py가 `render_role()`로 이 컬렉션 롤을 렌더링해 바이트 비교한다.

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
CASES = ROOT / "tests" / "golden" / "backup_cases.json"
ROLE = ROOT / "collections" / "ansible_collections" / "ppzxc" / "provisioning" / "roles" / "backup"
# 템플릿 이름(.j2 제외) -> 골든 파일 이름
TEMPLATES = {
    "profiles.yaml": "profiles.yaml",
    "restic.env": "restic.env",
    "host-agents-backup.service": "backup.service",
    "host-agents-backup.timer": "backup.timer",
    "host-agents-backup.cron": "backup.cron",
    "host-agents-backup.logrotate": "backup.logrotate",
}


def load_cases() -> dict[str, dict[str, Any]]:
    """케이스 이름 -> 변수. 케이스는 base 위에 얕게(최상위 키 단위) 덮어쓴다."""
    doc = json.loads(CASES.read_text(encoding="utf-8"))
    return {name: {**doc["base"], **over} for name, over in doc["cases"].items()}


def render_role(role_dir: Path, out_dir: Path, *, cwd: Path) -> None:
    """role_dir의 기본값과 템플릿으로 모든 케이스를 out_dir/<case>/에 렌더링한다(ansible-playbook 한 번)."""
    base = yaml.safe_load((role_dir / "defaults" / "main.yml").read_text(encoding="utf-8"))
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
                        for src, dest in TEMPLATES.items()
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
            env={**os.environ, "ANSIBLE_NOCOLOR": "1"},
            check=False,
        )
    if res.returncode != 0:
        raise RuntimeError(res.stdout + res.stderr)


def main() -> int:
    if len(sys.argv) != 2 or "IA_PATH" not in os.environ:
        print("usage: IA_PATH=<infra-automation> render_backup.py <out-dir>", file=sys.stderr)
        return 2
    ia = Path(os.environ["IA_PATH"]).resolve()
    out = Path(sys.argv[1]).resolve()
    shutil.rmtree(out, ignore_errors=True)
    render_role(ia / "roles" / "backup", out, cwd=ia)
    return 0


if __name__ == "__main__":
    sys.exit(main())
