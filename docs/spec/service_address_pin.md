# Service Address Pin (PIN)

운영자가 호스트·그룹 변수 `host_agents_service_address_pins`(Service 이름별 주소 목록 `[{name, address}]`)로 "이 Service 이름은 이 내부 주소"를
선언하면, 그 호스트의 hosts 파일(`/etc/hosts`)에 고유 마커 블록 하나를 쓴다. Service URL과 TLS 인증서 이름은 바꾸지 않는다.
롤 `service_address_pin`은 `monitoring` 롤이 Host Agents 입력을 해석한 직후, otelcol·restic 설정보다 먼저 돈다.
`agents_install`·`agents_config`·`backup` 태그에 속하고 Host Agents Backup Only 호스트도 대상이다(백업이 RustFS 이름을 쓰므로).
에이전트는 이름을 연결마다 다시 풀므로 블록이 바뀌어도 재기동하지 않는다.

기본값은 빈 목록이다. 빈 목록(선언 없음)은 hosts 파일에 블록이 없으면 파일을 전혀 건드리지 않고(소유·권한도 안 바꾼다), 블록이 있으면 지운다.
블록은 `# BEGIN ppzxc.provisioning service-address-pin` … `# END ppzxc.provisioning service-address-pin`으로 감싸고 `<주소> <이름>` 줄을 선언 순서대로 둔다.
블록을 쓸 때 파일은 `0644` `root:root`로 명시한다. 값(실제 주소)은 공개 저장소가 아니라 Semaphore 인벤토리 그룹·호스트 변수에 둔다.

태스크가 있는 행은 둘째 칸이 태스크 이름, 규칙 행은 둘째 칸이 설명이다. 검증은 테스트(`tests/`)와 1:1이다(`PIN-013`·`PIN-015`는 molecule도 본다).

| ID | 태스크 | 검증 |
|---|---|---|
| `PIN-010` | `Assert the pins name Service URL hosts and carry IP literals before any change` | `tests/test_service_address_pin.py` |
| `PIN-011` | `Check that each pinned name answers over TLS at its declared address (read-only, runs under --check)` | `tests/test_service_address_pin.py` |
| `PIN-012` | `Write the managed block (one marked block, other lines untouched)` | `tests/test_service_address_pin.py` |
| `PIN-013` | `Remove the managed block when no pin is declared` | `tests/test_service_address_pin.py`, `tests/test_service_address_pin.py`, `molecule/service_address_pin/verify.yml` |
| `PIN-020` | `Check that each pinned name answers over TLS at its declared address with the host's curl (raw, read-only, runs under --check)` | `tests/test_service_address_pin.py` |
| `PIN-021` | `Read the hosts file (raw, read-only)` | `tests/test_service_address_pin.py` |
| `PIN-022` | `Write the managed block (raw; one marked block, other lines untouched)` | `tests/test_service_address_pin.py` |

| ID | 규칙 | 검증 |
|---|---|---|
| `PIN-001` | 선언이 비었거나 모든 이름이 Service URL(OpenObserve·RustFS)의 호스트 이름이고 모든 주소가 IP 리터럴이면 오류가 없다(이름 비교는 대소문자 무시) | `tests/test_service_address_pin_rules.py` |
| `PIN-002` | 해석된 Service URL의 호스트 이름이 아닌 이름은 거부한다 | `tests/test_service_address_pin_rules.py` |
| `PIN-003` | IP 리터럴이 아닌 주소(호스트 이름, 범위 밖 숫자, 공백 포함, 영역 ID `%if`, 빈 값, 문자열이 아닌 값)는 거부한다 | `tests/test_service_address_pin_rules.py` |
| `PIN-004` | 선언이 목록이 아니거나, 항목이 `name`·`address` 두 키만 가진 매핑이 아니면 거부한다 | `tests/test_service_address_pin_rules.py` |
| `PIN-005` | 같은 이름을 서로 다른 두 주소로 선언하면 거부한다 | `tests/test_service_address_pin_rules.py` |
| `PIN-006` | 도달 확인 대상은 이름이 같은 Service URL마다 origin과 `이름:포트:주소`(IPv6는 대괄호)다. 포트는 Service URL의 것이다 | `tests/test_service_address_pin_rules.py` |
| `PIN-014` | 선언이 없는 호스트의 hosts 파일은 내용·권한·mtime이 그대로다 | `tests/test_service_address_pin.py` |
| `PIN-015` | 블록 생성·선언 변경·삭제가 동작하고 블록 밖 줄은 그대로이며 두 번째 실행은 변경 0건이다 | `tests/test_service_address_pin.py` |
| `PIN-016` | 점검 실행(`--check --diff`)은 바뀔 블록만 보여 주고 아무것도 쓰지 않는다 | `tests/test_service_address_pin.py` |
| `PIN-017` | 세 태그(`agents_install`·`agents_config`·`backup`) 실행 모두와 Backup Only 호스트에서 적용된다 | `tests/test_service_address_pin.py` |
| `PIN-018` | 그 밖의 태그(예 raid) 실행은 hosts 파일을 건드리지 않는다 | `tests/test_service_address_pin.py` |
| `PIN-007` | CentOS 6/7 raw 경로가 쓰는 hosts 파일 전체 내용은 modern `blockinfile`과 같다: 블록이 있으면 제자리 교체, 없으면 끝에 추가, 선언이 비면 삭제하고 블록 밖 줄은 그대로다 | `tests/test_service_address_pin_rules.py` |
| `PIN-030` | raw 경로가 modern과 같은 블록(`0644`)을 쓰고, 변경·삭제가 동작하며, 두 번째 실행은 변경 0건이다. 도달 확인은 호스트의 curl이 한다 | `tests/test_service_address_pin.py` |
| `PIN-031` | raw 경로에서 선언이 없고 블록도 없으면 hosts 파일의 내용·권한·mtime이 그대로다 | `tests/test_service_address_pin.py` |
| `PIN-032` | raw 경로에서 도달 확인이 실패하면 그 호스트만 실패하고 아무것도 쓰지 않는다(`--check`에서도) | `tests/test_service_address_pin.py` |
| `PIN-033` | raw 경로에서 호스트의 curl이 연결하지 못하면 그 호스트가 실패하고 hosts 파일은 그대로다 | `tests/test_service_address_pin.py` |
| `PIN-034` | raw 경로의 점검 실행(`--check --diff`)은 바뀔 블록을 보여 주고 아무것도 쓰지 않는다 | `tests/test_service_address_pin.py` |

## 사전 검증과 도달 확인

- 사전 검증(`PIN-010`)은 호스트를 바꾸기 전에 돈다. 실패하면 그 호스트의 hosts 파일은 그대로다.
- 도달 확인(`PIN-011`)은 대상 호스트에서 `curl --resolve <이름>:<포트>:<주소> <Service origin>`으로 이름·포트·주소를 고정해 연결한다.
  `-f`를 쓰지 않아 HTTP 상태 코드는 판정에 쓰지 않는다. curl이 연결·TLS(인증서 이름 검증 포함)를 끝내지 못할 때만 그 호스트가 실패한다.
  Service 쪽 출발지 허용 목록에 들어 있는지는 이 검사가 판정하지 않는다. 읽기 전용이라 `--check`에서도 돌고(`check_mode: false`),
  이미 같은 블록이 있어도 건너뛰지 않는다. 호스트에 `curl`이 없으면 그 호스트가 실패한다.
- 실패한 호스트만 중단되고 다른 호스트는 계속 돈다(`serial` 25% 배치 규칙은 그대로다).
- CentOS 6/7(`host_agents_is_legacy`) raw 경로(`tasks/raw.yml`)는 같은 결과를 낸다. 사전 검증(`PIN-010`)은 공통이고, 도달 확인(`PIN-020`)은 호스트의 `curl`을
  raw로 같은 인자로 돌린다. 쓰기는 컨트롤러가 hosts 파일 전체를 계산해(`PIN-007`) 공용 롤 `raw_provisioning`(upload)으로 올린다(`PIN-021`·`PIN-022`).
  내용이 이미 같으면 쓰지 않는다. 블록을 지울 때도 `0644` `root:root`로 쓰고, 내용이 같으면 권한만 어긋나 있어도 고치지 않는다.
