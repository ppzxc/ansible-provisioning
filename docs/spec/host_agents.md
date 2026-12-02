# Host Agents 진입점: 대상 규칙 (HAG)

진입점 `playbooks/host_agents.yml`(`site.yml`이 import). 이 단계는 롤 없이 대상 규칙과 앞 단계(접속 해석·입력 해석)만 갖는다.
Play 0(`target_hosts` 확인과 대상 해석: 선택된 호스트를 `add_host`로 그룹 `host_agents_targets`에 모은다) → Play 1(접속 해석, OpenBao 모드만) → Play 2(적용, 한 번에 25%) → Play 3(임시 키 정리, OpenBao 모드만).
규칙 행은 태스크가 없는 규칙이라 둘째 칸이 설명이고, 검증 테스트와 1:1이다.

| ID | 규칙 | 검증 |
|---|---|---|
| `HAG-001` | 대상은 `target_hosts` ∩ 호스트별 `enabled`(HAG-005·006)다. `target_hosts`의 토큰은 호스트 이름, 인벤토리 그룹 이름, `all`이고 쉼표·콜론·공백(앞뒤 공백 포함)으로 구분한다. 모든 토큰에 같은 규칙이 붙는다. `enabled`가 아닌 호스트는 대상 해석에서 Asset 문서 하나만 읽히고 접속 해석·입력 해석은 그 호스트의 Endpoint·Credential·비밀을 읽지 않는다 | `tests/test_host_agents_playbook.py` |
| `HAG-002` | target_hosts는 필수다. 없거나 비어 있으면 OpenBao를 읽기 전에(대상 해석 전에), 어떤 호스트도 건드리기 전에 실패한다(빠뜨린 변수가 모든 서버로 넓어지지 않게) | `tests/test_host_agents_playbook.py` |
| `HAG-003` | 한 번에 25%씩 돈다(`serial: 25%`). 첫 배치가 모두 실패하면 나머지 배치는 시작하지 않는다 | `tests/test_host_agents_playbook.py` |
| `HAG-004` | 접속 해석(Play 1)과 임시 키 정리(Play 3)는 `always` 태그라 `--tags` 실행에서도 돈다. 입력 해석도 롤 안에서 `always`다 | `tests/test_connection_structure.py` |
| `HAG-005` | 호스트마다 OpenBao Asset 문서(`inventory/assets/<이름>`)의 `host_agents.enabled`가 Host Agents 적용 여부를 정한다. true면 수집과 백업을 모두 설치·설정하고, false면 Host Agents 전체를 건너뛴다. `host_agents` 객체가 없으면 인벤토리 규칙(`servers` − `host_agents_excluded`)이 정한다(전환 기간). 인벤토리에도 없고 문서도 없는 호스트는 대상이 아니다 | `tests/test_host_agents_roster.py` |
| `HAG-006` | 우선순위는 호스트별·필드별로 env(Extra variable `host_agents_roster`, `tcpcheck`은 `host_agents_tcpcheck_excluded`도) > OpenBao 문서 > 인벤토리 그룹(`tcpcheck_excluded`)이다. `tcpcheck`의 마지막 기본은 true다. 결과에 각 값의 출처(`env`·`openbao`·`inventory`·`default`)가 남는다 | `tests/test_host_agents_roster.py` |
| `HAG-007` | Asset 문서의 `host_agents`가 객체가 아니거나 `enabled`가 없거나 `enabled`·`tcpcheck`·`o2_health_checker`가 bool이 아니면, env 재정의가 잘못돼도, 호스트 이름과 함께 실패한다. Asset 스키마도 같은 규칙이다(`enabled` 필수, 알 수 없는 키 거부) | `tests/test_host_agents_roster.py` |
| `HAG-008` | OpenBao 모드에서 `inventory/metadata/assets/`를 목록으로 읽어(폴더 항목 정리) 후보를 얻고 각 문서를 한 번씩 읽는다. 시크릿 문서는 읽지 않는다. 목록 거부(403)는 문서 경로와 상태 코드와 함께 실패한다. 로컬 모드는 OpenBao를 읽지 않는다 | `tests/test_host_agents_roster.py` |
| `HAG-009` | 선택된 호스트가 0대면(모두 `enabled`가 아니거나 이름이 틀림) 어떤 호스트도 건드리기 전에 실패하고, 건너뛴 호스트 이름을 메시지에 낸다. 성공처럼 끝나지 않는다 | `tests/test_host_agents_playbook.py` |
| `HAG-010` | 검사 호스트(서버 도달성 `tcp_check`와 OpenObserve 헬스 타이머를 돌리는 한 대)는 호스트별로 env(Extra variable `host_agents_roster`의 `o2_health_checker`) > OpenBao Asset 문서의 `host_agents.o2_health_checker` > 인벤토리(변수 `host_agents_o2_health_checker`가 가리키는 호스트만 true) 순의 첫 값이고, 어느 층에도 없으면 false다. 결과 true인 호스트가 검사 호스트이고 없으면 검사 호스트가 없다. 로컬 모드는 env > 인벤토리로 같은 해석을 한다. 결과에 출처가 남는다 | `tests/test_host_agents_roster.py` |
| `HAG-011` | 결과 true인 호스트가 2대 이상이면 그 호스트 이름들과 함께 실패한다. 검사 호스트가 `enabled`가 아니면(대상이 아니라 검사가 조용히 사라진다) 호스트 이름과 함께 실패한다. 문서나 env의 `o2_health_checker`가 bool이 아니면 호스트 이름과 함께 실패한다. Asset 스키마도 bool만 받는다 | `tests/test_host_agents_roster.py` |
| `HAG-012` | Play 0이 해석한 검사 호스트 이름(없으면 빈 문자열)을 대상 전체에 `host_agents_o2_health_checker`로 넘긴다. 검사 호스트가 이번 실행 대상이 아니어도 값은 같다. 검사 호스트가 2대 이상이면 어떤 호스트도 건드리기 전에 실패한다 | `tests/test_host_agents_playbook.py` |

## 접속 해석이 내는 값

`resolve_connection.yml`은 호스트마다 `_is_already_provisioned`(관리 계정으로 ssh 접속되면 참)와 `_connection.password_auth_exception`
(identity 없는 ssh Endpoint를 비밀번호로 로그인하면 참)을 낸다. `MON-020`(후속 티켓)이 이 두 값으로 설치 여부를 정한다 —
`site.yml`로 프로비저닝된 호스트는 첫째가 참이고, identity 없는 ssh Endpoint를 비밀번호로 로그인하면 둘째가 참이다([openbao.md](openbao.md) `BAO-011`).
