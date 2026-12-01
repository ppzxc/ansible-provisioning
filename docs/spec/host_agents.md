# Host Agents 진입점: 대상 규칙 (HAG)

진입점 `playbooks/host_agents.yml`(`site.yml`이 import). 이 단계는 롤 없이 대상 규칙과 앞 단계(접속 해석·입력 해석)만 갖는다.
Play 0(`target_hosts` 확인) → Play 1(접속 해석, OpenBao 모드만) → Play 2(적용, 한 번에 25%) → Play 3(임시 키 정리, OpenBao 모드만).
규칙 행은 태스크가 없는 규칙이라 둘째 칸이 설명이고, 검증 테스트와 1:1이다.

| ID | 규칙 | 검증 |
|---|---|---|
| `HAG-001` | 대상은 `target_hosts` ∩ `servers` − `host_agents_excluded`다. `target_hosts`에 쉼표로 여러 호스트를 줘도(공백 포함) 모든 호스트에 같은 교집합·제외 규칙이 붙는다. 제외·`servers` 밖 호스트의 문서는 읽지도 않는다 | `tests/test_host_agents_playbook.py` |
| `HAG-002` | target_hosts는 필수다. 없거나 비어 있으면 OpenBao를 읽기 전에, 어떤 호스트도 건드리기 전에 실패한다(빠뜨린 변수가 모든 서버로 넓어지지 않게) | `tests/test_host_agents_playbook.py` |
| `HAG-003` | 한 번에 25%씩 돈다(`serial: 25%`). 첫 배치가 모두 실패하면 나머지 배치는 시작하지 않는다 | `tests/test_host_agents_playbook.py` |
| `HAG-004` | 접속 해석(Play 1)과 임시 키 정리(Play 3)는 `always` 태그라 `--tags` 실행에서도 돈다. 입력 해석도 롤 안에서 `always`다 | `tests/test_connection_structure.py` |

## 접속 해석이 내는 값

`resolve_connection.yml`은 호스트마다 `_is_already_provisioned`(관리 계정으로 ssh 접속되면 참)와 `_connection.password_auth_exception`
(identity 없는 ssh Endpoint를 비밀번호로 로그인하면 참)을 낸다. `MON-020`(후속 티켓)이 이 두 값으로 설치 여부를 정한다 —
`site.yml`로 프로비저닝된 호스트는 첫째가 참이고, identity 없는 ssh Endpoint를 비밀번호로 로그인하면 둘째가 참이다([openbao.md](openbao.md) `BAO-011`).
