# ansible-provisioning

서버 프로비저닝 Ansible playbook 프로젝트. 현재 용도는 Host Agents(`monitoring`, `backup` 롤)이고, 이후 docker·유저 설정 등
다른 프로비저닝 용도를 같은 구조에 추가한다.

## 빠른 시작

```sh
uv sync --all-groups
uv run ansible-galaxy collection install -r collections/requirements.yml -p collections
uv run ansible-playbook site.yml -e target_hosts=host-a                  # 전체
uv run ansible-playbook playbooks/host_agents.yml -e target_hosts=host-a # 한 용도만
uv run ansible-lint
```

## 구조

```
site.yml                      진입점(playbooks/*.yml을 import)
playbooks/<용도>.yml          용도별 playbook (현재 host_agents.yml)
inventory/hosts.yml           예시 인벤토리(가명). 그룹 = 용도
inventory/group_vars|host_vars 변수 (이름공간 provisioning_<롤>_*, Host Agents 예외는 ADR-0001)
collections/requirements.yml  외부 컬렉션
collections/ansible_collections/ppzxc/provisioning/   인접 컬렉션
  roles/{monitoring,backup}/   용도별 롤(defaults·tasks·handlers·templates·files·meta)
docs/spec/*.md                스펙 표(Spec ID ↔ 태스크 이름 ↔ 검증)
docs/adr/                     결정 기록
tests/                        pytest
```

## 용도 추가

1. `roles/<용도>/` 롤 추가(`ppzxc/provisioning/roles/`)
2. `playbooks/<용도>.yml` 추가 + `site.yml`에 import 한 줄
3. 인벤토리에 그룹, `group_vars/<그룹>.yml`에 변수

## Host Agents 실행

```sh
uv run ansible-playbook -i <인벤토리> playbooks/host_agents.yml -e target_hosts=host-a,host-b
```

- 대상 = `target_hosts` ∩ `servers` − `host_agents_excluded`. `target_hosts`는 필수이고 한 번에 25%씩 돈다
  (`docs/spec/host_agents.md`).
- 입력 출처: 호스트(또는 그룹) 변수 `host_agents_openbao`가 **없으면** 로컬 인벤토리 변수 `host_agents_local_docs`를 읽고
  OpenBao를 쓰지 않는다. **있으면**(`{}`도 된다) OpenBao에서 접속(Endpoint·Credential·경유지)과 입력을 읽는다.
  OpenBao 값은 환경 변수 `VAULT_ADDR`, `VAULT_ROLE_ID`, `VAULT_SECRET_ID`로만 준다(`docs/spec/openbao.md`).
- 임시 개인키는 실행이 성공하든 실패하든 지운다(정리 플레이 + `ansible.cfg`의 `callbacks_enabled`).
- 게이트: `uv run pytest -m "not slow"`(빠른 것), `uv run pytest`(전체), `uv run ruff check . && uv run mypy`,
  `uv run python scripts/validate_specs.py`, `bash scripts/secret-scan.sh --all`,
  `uv run python scripts/check_infra_details.py --all`. 커밋 전 검사는 `lefthook install`.
