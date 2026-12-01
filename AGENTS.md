# AGENTS.md

서버 프로비저닝 Ansible playbook 프로젝트. 구조는 `README.md`의 "구조".

## 규칙

- **용도 = 롤 + playbook + 그룹**: 새 프로비저닝 용도는 `roles/<용도>/`, `playbooks/<용도>.yml`, 인벤토리 그룹으로 추가한다. Host Agents의 대상은 OpenBao Asset 문서의 `host_agents.enabled`가 정하고(`docs/adr/0007-*`), 문서에 객체가 없는 호스트만 인벤토리 그룹 `servers`·`host_agents_excluded`가 정한다.
- **멱등**: 모든 태스크는 두 번 돌려도 `changed=0`. 변경 시 핸들러로 재시작한다.
- **변수 이름공간**: `provisioning_<롤>_*`. 예외: `monitoring`·`backup`은 infra-automation 변수 이름을 그대로 쓴다(`docs/adr/0001-*`).
- **공개 저장소**: 가명만 쓴다(RFC 5737 IP, `example.com`, `host-a`). 시크릿은 환경 변수·vault로만, 시크릿 태스크는 `no_log: true`.
- **스펙**: 태스크 이름 `[ABC-NNN] ...` ↔ `docs/spec/*.md` 표.

## 명령

```sh
uv sync --all-groups
uv run ansible-galaxy collection install -r collections/requirements.yml -p collections
uv run ansible-lint
uv run ansible-playbook site.yml --syntax-check
```

## Agent skills

### Issue tracker

GitHub Issues(`ppzxc/ansible-provisioning`, `gh` CLI)로 이슈를 추적한다. See `docs/agents/issue-tracker.md`.

### Triage labels

기본 5개 라벨(`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`)을 그대로 쓴다. See `docs/agents/triage-labels.md`.

### Domain docs

single-context(루트 `GLOSSARY.md` + `docs/adr/`). See `docs/agents/domain.md`.
