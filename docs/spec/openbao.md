# OpenBao 읽기와 접속 해석 (BAO)

OpenBao 읽기(`openbao_doc`)와 서버 접속 해석(`openbao_connection`, `openbao_host_connection`)은 infra-automation(고정 SHA `68f1421`)의
`lookup_plugins/`·`filter_plugins/`·`playbooks/common/`을 컬렉션 양식으로 옮긴 것이다(FQCN `ppzxc.provisioning.*`).
규칙은 `plugins/module_utils/`(`openbao_reader.py`, `openbao_http.py`, `openbao_connection.py`, `openbao_required.py`)에 있고
lookup·filter는 얇은 어댑터다. 호출은 `host_agents_openbao` 블록이 있을 때만 일어난다([monitoring.md](monitoring.md)).

옮기지 않은 것: 관리 계정 목록(`admin_accounts`)과 삭제 계정(`removed_accounts`, `target_removed_users`). Host Agents는 `accounts`를 쓰지
않아 Operator 공개키 문서(`inventory/operators/*`)를 읽지 않는다. Host Provisioning(다음 스펙)이 필요하면 그때 옮긴다.

규칙 행은 태스크가 없는 규칙이라 둘째 칸이 설명이고, 검증 테스트와 1:1이다. 가짜 OpenBao는 `tests/openbao_fake.py`다(`BAO-022`).

| ID | 규칙 | 검증 |
|---|---|---|
| `BAO-001` | 읽기 지점은 네임스페이스 `infra`, 마운트 `inventory`·`secrets` 둘뿐이고 바꾸는 변수는 없다. 없는 문서(404)는 실패하고 `required=false`만 `{}`다. 403·연결 오류는 항상 실패한다. 알 수 없는 마운트는 요청 전에 거부한다. 한 Reader는 읽은 문서를 다시 읽지 않는다 | `tests/test_openbao_connection.py` |
| `BAO-002` | 인증은 AppRole뿐이다(평문 토큰 경로 없음). 플레이당 한 번 받은 토큰을 공유하고, 만료돼 403이면 한 번 다시 로그인한다. 정책 거부는 되풀이하지 않는다. 프로세스 캐시는 TTL-여유가 지나면 버린다 | `tests/test_openbao_connection.py`, `tests/test_openbao_doc_token_and_errors.py` |
| `BAO-003` | https는 인증서를 검증한다. 끄려면 변수·환경 변수로 명시하고, 사설 CA는 CA 파일로 준다. 읽을 수 없는 CA 파일은 원인 예외가 아니라 OpenBao 오류다 | `tests/test_openbao_connection.py` |
| `BAO-004` | OpenBao HTTP 호출은 리다이렉트를 따르지 않고(토큰·AppRole 본문 재전송 방지) 429는 `Retry-After`만큼(상한 있음) 기다렸다 제한 횟수만큼 다시 보낸다 | `tests/test_bao_http_no_redirect.py`, `tests/test_bao_http_retry.py` |
| `BAO-005` | 오류 메시지에는 문서 경로와 상태 코드만 있다(응답 본문·비밀 없음). `no_log` 태스크에서도 사유가 보이도록 표시 채널로 한 번 더 낸다. `quiet`면 `-vv`로 낮춘다 | `tests/test_openbao_doc_token_and_errors.py` |
| `BAO-010` | Endpoint는 선호 순서 목록(`[ssh]`)에서 등록된 첫 것을 고른다. 접속 성공 여부는 보지 않는다(다른 Endpoint로 넘어가지 않는다). 등록된 것이 없으면 실패한다. 쉼표 문자열 입력도 받는다 | `tests/test_openbao_connection.py`, `tests/test_connection_resolution.py` |
| `BAO-011` | 로그인: `identity: automation`이 있고 Credential을 바꾸지 않았으면 Automation Identity 키로 로그인하고 Credential `password`는 승격에만 쓴다. 아니면 Credential 자신의 비밀로 로그인한다. 프로비저닝 확인 값: 관리 계정으로 접속되면 `_is_already_provisioned`가 참이고, identity 없는 ssh Endpoint를 비밀번호로 로그인하면 `password_auth_exception`이 참이다(`ssh_key` Credential은 예외가 아니다). 요약에는 비밀이 없다 | `tests/test_openbao_connection.py`, `tests/test_connection_resolution.py` |
| `BAO-012` | 승격은 `become.method`(sudo·su·enable)이고 비밀번호는 `become.credential`의 것(없으면 로그인 Credential의 것)이다. `su`에 비밀번호가 없으면 실패한다 | `tests/test_openbao_connection.py` |
| `BAO-013` | via 경유지는 여러 단을 따라가며 경유지 Endpoint의 기본 Credential·identity를 쓰고, 순환·없는 참조는 실패다. 경유지는 키 로그인(identity·ssh_key)만 허용하며 ProxyCommand로 해석한다. 비밀번호 로그인 경유지는 접속 전에 `VIA-HOP-LOGIN`으로 거부한다 | `tests/test_openbao_connection.py`, `tests/test_connection_resolution.py`, `tests/test_host_agents_playbook.py` |
| `BAO-014` | 호스트당 접속 해석은 lookup 하나이고 같은 문서를 다시 읽지 않는다. 프로비저닝 대상(`connection_requires_access`)에 `access` 절이 없으면 해석 전에 `ACCESS-MISSING`으로 실패한다. Operator 문서는 읽지 않는다 | `tests/test_openbao_connection.py`, `tests/test_connection_resolution.py` |
| `BAO-015` | 역할별 openbao_required 선언 대비 필수 키 점검(필터 `openbao_required_gaps`)은 문서 경로 패턴과 키 이름만 돌려준다 | `tests/test_openbao_required_gaps.py` |
| `BAO-016` | 원격 Python은 기본 `/usr/bin/python3`이고 Asset 문서 `access.python_interpreter`만 바꿀 수 있다. 절대 경로여야 하고 venv·semaphore·임시 경로는 거부한다 | `tests/test_openbao_connection.py`, `tests/test_connection_resolution.py` |
| `BAO-017` | SSH 구식 알고리즘(`-o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa`, `raw_provisioning.SSH_LEGACY_ALGORITHMS`)은 호스트별로 env(Extra variable `ssh_legacy_algorithms`, 호스트 → bool 맵) > 선택된 ssh Endpoint의 `legacy_algorithms` > 인벤토리 호스트 변수 `ssh_legacy_algorithms` > false 순의 첫 값이다. 참이면 두 옵션을 SSH 프로브 argv와 `ansible_ssh_common_args`(ProxyCommand 뒤)에 붙이고, 둘은 한 builder(`openbao_ssh_options`)에서 나온다. 최종 호스트에만 붙고 경유지(via) 각 단과 경유지 Endpoint의 값은 쓰지 않는다. bool이 아닌 값(`"yes"` 등)은 호스트 이름을 담아 실패하고 스키마도 거부한다. env와 인벤토리는 이름이 같아 Ansible이 합쳐 주므로 env 맵을 주면 그 실행에서 인벤토리 값은 가려진다(맵에 없는 호스트는 OpenBao, 그다음 false). 값이 없으면 동작은 바뀌지 않는다 | `tests/test_openbao_connection.py`, `tests/test_connection_resolution.py`, `tests/test_connection_structure.py` |
| `BAO-020` | 임시 개인키 파일은 실행 성공·실패와 관계없이 지워진다: 정상은 정리 플레이, 호스트 실패는 rescue, 뒤 플레이에서 모든 호스트가 실패해 정리 플레이가 못 돌 때는 callback `ppzxc.provisioning.openbao_key_cleanup`이 지운다. 키 쓰기·암호문 제거가 실패하면 만들던 파일도 지운다. 12시간 넘은 잔여 파일은 다음 실행 첫머리가 지운다 | `tests/test_openbao_key_cleanup.py`, `tests/test_connection_resolution.py`, `tests/test_host_agents_playbook.py` |
| `BAO-021` | 비밀을 싣는 태스크(토큰, 접속 묶음, 키 쓰기, 접속 변수)는 모두 `no_log: true`다 | `tests/test_connection_structure.py` |
| `BAO-022` | 가짜 OpenBao(`tests/openbao_fake.py`)는 KV v2 읽기·AppRole 로그인·`index.yml`/스키마 검사를 흉내 낸다. 스키마·fixture는 infra-automation에서 Host Agents가 읽는 것만 옮겼고 가명만 쓴다 | `tests/test_openbao_fake.py` |
