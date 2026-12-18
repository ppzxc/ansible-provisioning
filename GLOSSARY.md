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
Host Agents 대상에서 빠지는 것. OpenBao Asset 문서의 `host_agents.enabled: false`(또는 전환 기간에 문서에 객체가 없을 때 인벤토리 그룹 `host_agents_excluded`)가 정한다. 수집·백업 중 하나만 설치하는 부분 설치는 없다(모두 설치 또는 아예 설치 안 함)

**대상 규칙**:
`target_hosts` ∩ 호스트별 `enabled`. `enabled`는 env(`host_agents_roster`) > OpenBao Asset 문서의 `host_agents.enabled` > 인벤토리(`servers` 중 `host_agents_excluded`가 아닌 것) 순으로 정한다. `target_hosts`는 필수이고 한 번에 25%씩 돈다. 대상이 0대면 실패한다

**Raw Provisioning Path**:
Python 3.7+가 없는 CentOS 6/7 호스트에 Ansible 모듈 대신 `ansible.builtin.raw`로 같은 결과를 내는 경로. 쓰기 전 확인·이동 헬퍼와 변경 여부 규약(내용 해시·모드 비교)을 공용 롤(`raw_provisioning`)이 갖고, `--check`에서는 아무것도 바꾸지 않는다. 결정 요지는 `docs/adr/0002-raw-provisioning-path.md`
_Avoid_: raw 모드, raw 폴백

**Envelope Parsing**:
수집기가 로그 줄의 고정 포맷이 정한 필드(시각, 프로세스, pid, 포맷이 가진 경우의 severity)만 구조화 필드로 올리는 것. 원문은 본문으로 그대로 두고 바꾸지 않는다. 메시지의 의미(누가 로그인했나 등) 해석은 Envelope Parsing이 아니고 중앙(OpenObserve)에서 한다. 파싱에 실패한 줄도 버리지 않고 `log.parse_error=true`를 붙인다
_Avoid_: 로그 파싱(엣지 층만 뜻할 때), 정규화

**Service**:
여러 작업이 함께 쓰는 공유 시스템(OpenObserve, RustFS 등). 주소(Service URL)를 한 번만 두고, 호스트 이름은 Service Address Pin이 가리킬 수 있는 유일한 이름이다
_Avoid_: 에이전트(이 공유 시스템을 가리킬 때)

**Endpoint**:
자산에 닿는 한 가지 방법: 주소, 포트, 프로토콜, 기본 Credential. 다른 자산의 Endpoint를 경유(`via`)할 수 있고 자산은 여러 개를 가질 수 있다. 접속은 OpenBao Endpoint에서 읽는다
_Avoid_: 접속 정보, 타깃

**백업 저장소 점검·정리(Repo Maintenance)**:
호스트에 접속하지 않고 컨트롤러에서 호스트별 restic 저장소를 점검(`check`, 첫째 일요일 KST에는 10% 읽기 검사)하고, 점검이 성공한 호스트만 보존 정책(daily 7, weekly 4, monthly 12)으로 정리(`forget --prune`)하는 작업. 진입점은 `playbooks/host_agents_maintenance.yml`, 명세 ID는 `BAK-070~BAK-090`이고 `backup_maintenance_mode`로 `full`·`check`·`preview`를 고른다
_Avoid_: 백업 정리 잡, 백업 점검 태스크

**Spec ID**:
`[ABC-NNN]` 형식. 태스크 이름 ↔ `docs/spec/*.md` 표 ↔ 검증을 잇는 키

**Service Address Pin**:
호스트(또는 그룹) 변수 `host_agents_service_address_pins`로 "이 Service 이름은 이 내부 주소"를 선언하면 그 호스트의 hosts 파일에 마커 블록 하나로 쓰는 것. 이름은 해석된 Service URL(OpenObserve·RustFS)의 호스트 이름, 주소는 IP 리터럴이어야 하고, 쓰기 전에 이름·주소 조합으로 TLS 연결이 되는지 확인한다(연결 실패만 실패, HTTP 상태는 무시). 선언이 없으면 파일을 건드리지 않고 비우면 블록을 지운다. 명세 ID는 `PIN-*`
_Avoid_: hosts 덮어쓰기, DNS 오버라이드
