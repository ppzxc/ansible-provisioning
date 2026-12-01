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
