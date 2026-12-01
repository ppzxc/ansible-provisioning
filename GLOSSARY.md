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
용도에 대응하는 인벤토리 그룹(예: `monitoring`). 용도별 변수는 `group_vars/<그룹>.yml`에 둔다
_Avoid_: 타깃 서버

**모니터링(monitoring)**:
첫 용도. `otelcol`과 `restic` 두 롤을 `monitoring` 그룹에 적용한다

**otelcol**:
OpenTelemetry Collector. 호스트의 텔레메트리를 수집·전송하는 에이전트
_Avoid_: 수집기(모호함)

**restic**:
백업 도구. 호스트 데이터를 저장소로 백업한다
_Avoid_: 백업 에이전트

**Spec ID**:
`[ABC-NNN]` 형식. 태스크 이름 ↔ `docs/spec/*.md` 표 ↔ 검증을 잇는 키
