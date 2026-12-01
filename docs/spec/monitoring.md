# monitoring 롤: Host Agents 입력 해석 (MON-030~035)

수집 에이전트(`otelcol-contrib`)를 다루는 롤 `ppzxc.provisioning.monitoring`. 이 단계(스펙 #1 / 티켓 #2)는 **입력 해석**만 갖는다.
OS 프로브(`MON-020~029`), 리소스 속성(`MON-036~038`), 설치·설정 태스크는 후속 티켓이 같은 ID로 이 표에 더한다.
태스크 파일: `roles/monitoring/tasks/agents_input.yml`. 규칙 구현: `plugins/module_utils/host_agents_inputs.py`(필터 `ppzxc.provisioning.host_agents_*`).

## Host Agents 입력

호스트 하나의 에이전트 설정 객체다. 출처는 둘이고 **검증 규칙은 하나**다.

| 출처 | 조건 | 어디서 읽나 |
|---|---|---|
| 로컬 인벤토리 변수 | 변수 `host_agents_openbao`가 없다 | 호스트 변수 `host_agents_local_docs`(아래 문서 패턴을 키로 한 맵). OpenBao는 읽지 않는다 |
| OpenBao | 변수 `host_agents_openbao`가 있다(`{}`도 된다) | 공용 읽기 지점. 호스트마다 컨트롤러에서 읽는다([openbao.md](openbao.md)) |

읽는 문서 패턴과 필수 키(`vars/main.yml`의 `monitoring_openbao_required`)는 두 출처가 같다.

| 문서 패턴 | 필수 키 |
|---|---|
| `inventory/assets/+` | `description` (`agents` 절은 선택) |
| `secrets/assets/+/agents` | `rustfs_access_key`, `rustfs_secret_key`, `restic_password` (`ingest_token`은 수집 에이전트를 설치하는 호스트만) |
| `inventory/services/openobserve` | `url` |
| `inventory/services/rustfs` | `url` |

필수 키 누락, `security_logs` 경로·필수 백업 경로를 겨냥한 제외, 잘못된 글롭·버킷 이름·불리언은 **호스트를 바꾸기 전에** 그 호스트만
실패시킨다(check 모드 포함). 결과 `host_agents_inputs`에는 비밀 값이 없고, 비밀은 `host_agents_secrets` 팩트로만 둔다.

## 태스크

| ID | 태스크 이름 | 모듈 | 멱등성·비고 |
|---|---|---|---|
| `MON-030` | `Read the agents documents (OpenBao when the host_agents_openbao block exists, else local inventory variables)` | `ansible.builtin.set_fact` | 읽기 전용. `check_mode: false`, `no_log`. OpenBao 오류는 `errors='warn'`로 경로·상태만 경고한다 |
| `MON-031` | `Assert every agents document was read and carries its declared required keys` | `ansible.builtin.assert` | 읽기 전용. 문서 없음·필수 키 누락의 이름만 낸다(값 없음) |
| `MON-032` | `Resolve the agents inputs (Asset clause + secrets + shared services)` | `ansible.builtin.set_fact` | 순수 함수(`no_log`) |
| `MON-033` | `Merge agents inputs with the standard lists` | `ansible.builtin.set_fact` | 순수 함수(비밀 미포함) |
| `MON-034` | `Assert agents inputs are valid before any change` | `ansible.builtin.assert` | 읽기 전용. 오류가 있으면 check 모드에서도 실패 |
| `MON-035` | `Set agents secrets as host facts` | `ansible.builtin.set_fact` | 순수 함수(`no_log`) |
