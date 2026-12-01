# 프로비저닝

이 저장소(서버 프로비저닝)에서 쓰는 말. 코드·테스트·이슈·커밋에서 이 용어를 그대로 쓴다.

## Language

**용도(Purpose)**:
프로비저닝 한 종류(예: 모니터링, docker, 유저). 롤 + playbook + 인벤토리 그룹이 한 벌로 대응한다
_Avoid_: 기능, 모듈

**롤(Role)**:
용도 하나를 설치·설정하는 Ansible 롤. `ppzxc.provisioning` 컬렉션의 `roles/<용도>/`에 둔다
_Avoid_: 플레이북 조각

**프로비저닝(Provisioning)**:
대상 호스트를 원하는 상태로 설치·설정하는 일. 멱등이라 두 번 돌려도 `changed=0`이다
_Avoid_: 배포, 셋업

**실행(Run)**:
`site.yml` 또는 `playbooks/<용도>.yml` 한 번
_Avoid_: 작업, 잡

**대상 그룹**:
용도에 대응하는 인벤토리 그룹(예: `servers`). 용도별 변수는 `group_vars/<그룹>.yml`에 둔다
_Avoid_: 타깃 서버

**Host Agents**:
첫 용도. 수집 에이전트(`otelcol-contrib`)와 백업 에이전트(`restic`/`resticprofile`)를 서버에 설치·설정한다. 롤은 `monitoring`(수집)·`backup`(백업)이고 `playbooks/host_agents.yml`이 진입점이다

**Host Agents 입력**:
호스트 하나의 에이전트 설정 객체. 출처는 로컬 인벤토리 변수(`host_agents_local_docs`, `host_agents_openbao` 블록 없음) 또는 OpenBao(블록 있음)이고 검증 규칙은 같다. 필수 키가 빠지면 호스트를 바꾸기 전에 실패한다

**Host Agents Exclusion**:
`host_agents_excluded` 그룹. 이 그룹의 호스트는 Host Agents 대상에서 빠진다

**대상 규칙**:
`target_hosts` ∩ `servers` − `host_agents_excluded`. `target_hosts`는 필수이고 한 번에 25%씩 돈다

**Spec ID**:
`[ABC-NNN]` 형식. 태스크 이름 ↔ `docs/spec/*.md` 표 ↔ 검증을 잇는 키
