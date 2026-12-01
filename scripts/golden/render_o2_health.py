#!/usr/bin/env python3
"""OpenObserve 생존 타이머 템플릿(env·service·timer) 골든 렌더러.

* 골든 생성(기준): infra-automation을 고정 SHA(68f1421cae06)에서 렌더링한다.
      IA_PATH=/path/to/infra-automation uv run python scripts/golden/render_o2_health.py tests/golden/o2_health
  골든은 공개 저장소용 가명 치환(PSEUDONYMS)만 IA 출력과 다르다.
* 대상 렌더링: tests/test_o2_health_golden.py가 `render_role()`로 이 컬렉션 롤을 렌더링해 바이트 비교한다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
ROLE = ROOT / "collections" / "ansible_collections" / "ppzxc" / "provisioning" / "roles" / "monitoring"
TEMPLATES = ("env", "service", "timer")
# IA 출력에서 공개 저장소에 둘 수 없는 문자열 -> 가명. 롤 쪽 템플릿이 이미 가명이라 골든만 치환한다.
PSEUDONYMS = {
    "https://"
    + "github.com/ppzxc/infra-automation/blob/main/docs/runbooks/alerts.md": "https://example.com/runbooks/alerts.md"
}

CASES: dict[str, dict[str, Any]] = {
    "no_token": {"_alert_notify": {"url": "https://hook.example.com/notify-0001"}},
    "token_default_header": {
        "_alert_notify": {"url": "https://hook.example.com/notify-0001", "token": "tok-fake-0002"}
    },
    "token_named_header_ca": {
        "_alert_notify": {
            "url": "https://hook.example.com/notify-0001",
            "token": "tok-fake-0002",
            "auth_header": "X-Alert-Auth",
        },
        "o2_ca_file": "/etc/pki/ca-trust/source/anchors/o2-ca.pem",
        "o2_health_interval": "1min",
        "o2_health_renotify_minutes": 30,
    },
}
BASE = {"o2_endpoint": "https://o2.example.com:5080", "o2_ca_file": ""}


def render_role(role_dir: Path, out_dir: Path, *, cwd: Path, env: dict[str, str] | None = None) -> None:
    """role_dir의 기본값·템플릿으로 모든 케이스를 out_dir/<case>/<env|service|timer>에 렌더링한다."""
    base = yaml.safe_load((role_dir / "defaults" / "main.yml").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        plays: list[dict[str, Any]] = []
        for name, over in CASES.items():
            (tmp / f"{name}.vars.yml").write_text(yaml.safe_dump({**base, **BASE, **over}), encoding="utf-8")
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
                                "src": str(role_dir / "templates" / f"openobserve-health.{kind}.j2"),
                                "dest": str(out_dir / name / kind),
                            }
                        }
                        for kind in TEMPLATES
                    ],
                }
            )
        (tmp / "render.yml").write_text(yaml.safe_dump(plays), encoding="utf-8")
        res = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", str(tmp / "render.yml")],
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
        print("usage: IA_PATH=<infra-automation> render_o2_health.py <out-dir>", file=sys.stderr)
        return 2
    ia = Path(os.environ["IA_PATH"]).resolve()
    out = Path(sys.argv[1]).resolve()
    shutil.rmtree(out, ignore_errors=True)
    render_role(
        ia / "roles" / "monitoring", out, cwd=ia, env={"ANSIBLE_BECOME": "false"}
    )  # IA ansible.cfg는 become이 켜져 있어 root 소유로 쓴다
    for path in out.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            for real, pseudo in PSEUDONYMS.items():
                text = text.replace(real, pseudo)
            path.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
