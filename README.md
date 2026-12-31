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
playbooks/<용도>.yml          용도별 playbook (host_agents.yml·host_agents_maintenance.yml). 공용 플레이는 playbooks/common/
inventory/hosts.yml           예시 인벤토리(가명). 전환 기간 폴백 그룹 = servers, host_agents_excluded, tcpcheck_excluded
inventory/group_vars|host_vars 변수 (이름공간 provisioning_<롤>_*, Host Agents 예외는 ADR-0001)
collections/requirements.yml  외부 컬렉션
collections/ansible_collections/ppzxc/provisioning/   인접 컬렉션
  roles/monitoring/            수집 에이전트(otelcol-contrib)
  roles/backup/                백업 에이전트(restic/resticprofile)
  roles/agent_binary/          두 롤이 같이 쓰는 바이너리 받기·전달·전환과 버전 표
  roles/raw_provisioning/      CentOS 6/7 raw 경로 공용 헬퍼
  roles/service_address_pin/   Service Address Pin(hosts 파일 마커 블록)
  plugins/{lookup,filter,callback,module_utils}/   OpenBao 읽기·접속 해석, 입력·raw 규칙, 임시 키 정리
docs/spec/*.md                스펙 표(Spec ID ↔ 태스크 이름 ↔ 검증)
docs/adr/                     결정 기록
docs/host-agents-deploy-inventory.md  Host Agents 배포 내역서
molecule/                     실제 컨테이너 시나리오(monitoring, backup, service_address_pin). 느리고 CI가 돈다
tests/                        pytest(빠른 것 + slow)와 tests/golden/(렌더링 기준)
scripts/                      게이트(명세·시크릿·인프라 상세 검사)와 golden 생성기
GLOSSARY.md                   용어
```

## 용도 추가

1. `roles/<용도>/` 롤 추가(`ppzxc/provisioning/roles/`)
2. `playbooks/<용도>.yml` 추가 + `site.yml`에 import 한 줄
3. 인벤토리에 그룹, `group_vars/<그룹>.yml`에 변수

## Host Agents 실행

```sh
uv run ansible-playbook -i <인벤토리> playbooks/host_agents.yml -e target_hosts=host-a,host-b
```

- 대상 = `target_hosts` ∩ 호스트별 `enabled`. `target_hosts`는 필수(호스트 이름, 인벤토리 그룹 이름, `all`)이고 한 번에 25%씩 돈다.
  선택된 호스트가 0대면 실패한다(`docs/spec/host_agents.md`). 대상 선택은 아래 "대상 선택"을 본다.
- 입력 출처: 호스트(또는 그룹) 변수 `host_agents_openbao`가 **없으면** 로컬 인벤토리 변수 `host_agents_local_docs`를 읽고
  OpenBao를 쓰지 않는다. **있으면**(`{}`도 된다) OpenBao에서 접속(Endpoint·Credential·경유지)과 입력을 읽는다.
  OpenBao 값은 환경 변수 `VAULT_ADDR`, `VAULT_ROLE_ID`, `VAULT_SECRET_ID`로만 준다(`docs/spec/openbao.md`).
- 임시 개인키는 실행이 성공하든 실패하든 지운다(정리 플레이 + `ansible.cfg`의 `callbacks_enabled`).
- 게이트: `uv run pytest -m "not slow"`(빠른 것), `uv run pytest`(전체), `uv run ruff check . && uv run mypy`,
  `uv run python scripts/validate_specs.py`, `bash scripts/secret-scan.sh --all`,
  `uv run python scripts/check_infra_details.py --all`. 커밋 전 검사는 `lefthook install`.

## 대상 선택 (OpenBao `host_agents`)

호스트마다 OpenBao Asset 문서(`inventory/assets/<이름>`)의 `host_agents` 객체가 Host Agents 적용 여부를 정한다(`docs/adr/0007-*`).

```yaml
host_agents:
  enabled: true     # 필수. true = 수집(otelcol)과 백업(restic)을 모두 설치·설정, false = Host Agents 전체를 건너뜀
  tcpcheck: true    # 선택(기본 true). false면 서버 도달성(tcp_check) 검사 대상에서 뺀다
  o2_health_checker: true  # 선택(기본 false). true인 호스트가 서버 도달성 검사와 OpenObserve 헬스 타이머를 돌린다. 전체에서 한 대만 true여야 한다
```

- 수집과 백업 중 하나만 설치하는 부분 설치는 없다(모두 설치 또는 아예 설치 안 함).
- 우선순위는 호스트별·필드별로 **env > OpenBao > 인벤토리**다. env는 Extra variable `host_agents_roster`
  (`{host-a: {enabled: false}}`, 한 번의 실행에서만 덮어쓴다)와 `host_agents_tcpcheck_excluded`(목록, `tcpcheck: false`)다.
- `o2_health_checker`의 env는 `host_agents_roster`의 호스트별 값이고, 인벤토리 층은 `all` 변수 `host_agents_o2_health_checker`(호스트 이름 하나)다.
  group·host 수준 변수는 해석 플레이(localhost)가 보지 못하므로 `all` 변수로만 준다. Extra variable `host_agents_o2_health_checker`를 직접 주면 그 값이 대상 전체에서 이긴다. 다만 해석은 이 값을 인벤토리 층으로 읽으므로 OpenBao 문서와 다른 호스트를 가리키면 "검사 호스트 2대"로 실패한다. env로 바꿀 때는 `host_agents_roster`의 `o2_health_checker`를 쓴다.
- **SSH 구식 알고리즘**(호스트 키가 `ssh-rsa`뿐인 오래된 호스트): ssh Endpoint의 `legacy_algorithms: true`가 접속 인자와 SSH 프로브에
  `-o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa`를 붙인다. env > OpenBao > 인벤토리: Extra variable `ssh_legacy_algorithms_override`(`{host-a: true}`) > Endpoint 필드 > 호스트 변수 `ssh_legacy_algorithms`.
- **전환 기간**: 문서에 `host_agents` 객체가 없는 호스트는 인벤토리 그룹이 정한다(`servers` 중 `host_agents_excluded`가 아닌 것, `tcpcheck_excluded`는 `tcpcheck: false`).
  모든 호스트에 객체를 시딩하면 인벤토리의 그룹을 걷어낸다.
- 시딩 주의: KV v2는 문서 **전체를 교체**한다. 기존 문서를 읽어 `host_agents`만 더해 쓰고, 쓴 뒤 다른 필드가 그대로인지 비교한다. 쓰기 전 문서를 백업한다.
- 해석은 `inventory/metadata/assets/` 목록(list) 권한과 Asset 문서 읽기 권한을 쓴다. AppRole 정책에 목록 권한이 있어야 한다.
- `target_hosts`에 이름을 준 호스트가 `enabled`가 아니면 건너뛰고 이름을 알려 준다. 인벤토리에 없고 OpenBao에만 있는 호스트도 `enabled: true`면 대상이다.

## Semaphore 템플릿 등록

두 템플릿 모두 Playbook은 `playbooks/host_agents.yml`, Repository는 이 저장소, Inventory는 Static 인벤토리다
(변수 `host_agents_openbao: {}`를 all 변수로 둔다. 그룹은 전환 기간 폴백으로만 필요하다). **Limit은 비워 둔다**(고정하면 일부 호스트만 처리되고도 성공으로 보인다).
Survey variables에 `target_hosts`(쉼표로 구분한 호스트 이름, 필수, 기본값 없음)를 둔다. 전체에 적용하려면 `all`을 직접 입력한다(`host_agents.enabled`인 호스트 전체).
Host Agents를 적용하지 않을 호스트는 템플릿이 아니라 OpenBao Asset 문서의 `host_agents.enabled: false`로 정한다.

| 템플릿 이름 | CLI args | 하는 일 |
|---|---|---|
| `[에이전트] 수집·백업 에이전트 설치와 설정 (전체)` | 없음(태그 없음) | 바이너리 설치, 설정, 스케줄, repo 초기화, 등록 이벤트 전체 |
| `[에이전트] 수집·백업 에이전트 설정만 재적용` | `--tags agents_config` | 두 에이전트의 설정만 다시 적용. 설치·repo 초기화·등록 이벤트 없음 |

- 접속 해석·입력 검증·임시 키 정리는 어느 태그로 돌려도 항상 먼저 돈다.
- 명령행에서는 `--tags backup`으로 백업 단계만 돌릴 수 있다(템플릿으로는 두지 않는다).
- 설정만 재적용 템플릿은 Dry Run(`--check`)과 Diff(`--diff`)를 켜면 호스트를 하나도 바꾸지 않고 바뀔 내용만 보여 준다.
  CentOS 6/7(Raw Provisioning Path)도 `--check`에서는 아무것도 바꾸지 않고 렌더링본과 원격의 차이만 출력한다.
- 로컬에서는 `uv run ansible-playbook -i <인벤토리> playbooks/host_agents.yml -e target_hosts=host-a --tags agents_config --check --diff`.

### Environment(변수 그룹)

OpenBao를 읽는 템플릿에는 AppRole 하나를 담은 Environment를 연결한다. **값은 세 개뿐이다.** 평문 토큰은 넣지 않는다.

| 이름 | 종류 | 내용 |
|---|---|---|
| `VAULT_ADDR` | Environment variable | OpenBao 주소(예: `https://openbao.example.com:8200`) |
| `VAULT_ROLE_ID` | Secret | 이 저장소 전용 AppRole의 role_id |
| `VAULT_SECRET_ID` | Secret | 그 AppRole의 secret_id |

사설 CA는 `VAULT_CACERT`(러너의 CA 파일 경로)로 준다. AppRole과 정책의 정의는 OpenBao를 관리하는 쪽의 몫이고 이 저장소에 없다.

## 백업 저장소 점검·정리 (Repo Maintenance)

```sh
# 전체 enabled 호스트 점검 후 정리(기본 full)
uv run ansible-playbook -i <인벤토리> playbooks/host_agents_maintenance.yml

# 한 호스트만 점검(저장소 변경 없음)
uv run ansible-playbook -i <인벤토리> playbooks/host_agents_maintenance.yml \
  -e target_hosts=host-a -e backup_maintenance_mode=check

# 정리 미리 보기: 지울/남길 스냅샷 개수만 출력하고 저장소는 바꾸지 않는다
uv run ansible-playbook -i <인벤토리> playbooks/host_agents_maintenance.yml \
  -e target_hosts=host-a -e backup_maintenance_mode=preview
```

- 컨트롤러에서만 실행하고 호스트에는 접속하지 않는다(`connection: local`). 대상은 `target_hosts` ∩ 호스트별
  `host_agents.enabled`(env > OpenBao Asset 문서 > 인벤토리)이고, `target_hosts`를 비우면 `all`(enabled 전체)이다.
  쉼표·콜론·공백으로 구분한 호스트 이름, 인벤토리 그룹 이름, `all`을 받는다.
- 실행 방식은 `backup_maintenance_mode`: `full`(기본, check → 정리), `check`(점검만), `preview`(정리 미리 보기).
  읽기 검사는 `backup_maintenance_read_subset=auto|always|never`(기본 `auto`: 매월 첫째 일요일 `Asia/Seoul` 달력)다.
- 시크릿(호스트별 `restic_password`, RustFS 유지보수 키, OpenObserve 수집 자격)은 OpenBao
  `backup_openbao_required` 문서에서 읽고, `no_log`와 restic 환경 변수로만 다룬다. 필수 키가 빠진 호스트는 명령 전에 그
  호스트만 실패하며 오류에는 키 이름만 나온다.
- 컨트롤러 restic은 호스트용과 같은 `agent_binary` 버전 표(`host_agents_versions`·`host_agents_checksums`)에서 꺼내
  sha256을 검증해 캐시한다. 점검이 모두 성공한 호스트만 보존 정책(daily 7, weekly 4, monthly 12)으로 정리하고,
  강제 `unlock`은 하지 않는다(`--retry-lock=30m`).
- 실패 대응: `check` 실패는 `backup_logs`의 `job=maintenance`, `command=check`, `success=false`(무결성 검사 실패 알림)로
  남고 그 호스트의 정리는 건너뛴다. 이벤트 전송 실패도 실행 실패다. 한 호스트라도 실패하면 Semaphore 실행은 실패지만
  다른 호스트는 끝까지 처리된다. `8일` 이상 `command=check` 이벤트가 없으면 유지보수 누락 알림이 울린다.

### Semaphore 템플릿 등록 (Repo Maintenance)

| 템플릿 이름 | Playbook | Repository | Inventory | Schedule |
|---|---|---|---|---|
| `[백업] 백업 저장소 점검·정리 (매일)` | `playbooks/host_agents_maintenance.yml` | 이 저장소(`ansible-provisioning`) | Static, 호스트 없음(`all: hosts: {}`) | 매일 05:00 KST — Semaphore 시간대가 UTC면 `0 20 * * *` |

- Environment: `VAULT_ADDR`(Environment variable), `VAULT_ROLE_ID`·`VAULT_SECRET_ID`(Secret). 전용 `backup_maintenance`
  계열 AppRole과 같은 정책 묶음(inventory-base, asset-agents, rustfs-maintenance, openobserve-ingest, host-agents-roster)을 쓴다.
  평문 토큰은 넣지 않는다.
- Survey variable(수동 실행 선택): `target_hosts`(비우면 전체 `all`), `backup_maintenance_read_subset`
  (`auto`/`always`/`never`), `backup_maintenance_mode`(`full`/`check`/`preview`). 예약 실행은 기본값(`all`, `auto`, `full`)을 쓴다.
- 전환 순서: ① 새 템플릿을 `backup_maintenance_mode=check`로 기존 예약과 같은 날 돌려 호스트별 `check` 결과를 대조한다.
  ② `preview`로 지울 스냅샷 개수를 다음 날 기존 실행의 실제 정리 개수와 맞춘다. ③ 기존 템플릿 예약을 끄고 새 템플릿
  예약(05:00 KST)을 켜 같은 날 두 번 정리되지 않게 한다. ④ 다음 날 유지보수 누락 알림이 울리지 않는지 확인한다.

## `--check --diff` 대조와 카나리 순서

infra-automation으로 이미 적용한 호스트를 이 저장소로 옮길 때는 두 저장소를 같은 날 각각 적용하지 않는다. 대조는 이 저장소의
설정만 재적용을 `--check --diff`로 돌려 **변경이 0건인지** 보는 것이다.

1. 대조: OS 경로별로 최소 1대씩(현대 경로, EL7 raw, EL6 raw, `tcp_check` 검사 호스트)을 `target_hosts`로 주고 `--check --diff`. 차이가 있으면 원인을 푼 뒤에만 다음으로 간다.
2. 카나리: 한 대에 설치와 설정 (전체)를 적용하고 한 번 더 돌려 `changed=0`을 본다. 등록 이벤트(`job=inventory`)와 다음 날 백업 스냅샷·수집 건수를 확인한다.
   CentOS 6/7 첫 호스트는 적용 전에 `ansible -m raw -a 'cat /etc/redhat-release' <host>`로 접속을 확인한다.
3. 확대: 나머지에 적용한다(한 번에 25%씩).
4. 템플릿 둘을 이 저장소로 옮긴다.

## Service Address Pin 적용 순서

공인 IP를 내리는 내부망 서버가 같은 Service 이름(OpenObserve·RustFS)을 내부 경로로 쓰게 한다. Service URL과 TLS 인증서 이름은 바꾸지 않는다.
선언은 호스트(또는 그룹) 변수에 둔다. 실제 주소 값은 공개 저장소가 아니라 Semaphore 인벤토리 그룹·호스트 변수에만 둔다.

```yaml
host_agents_service_address_pins:
  - name: openobserve.example.com   # 해석된 Service URL의 호스트 이름이어야 한다
    address: 192.0.2.50             # IP 리터럴
  - name: rustfs.example.com
    address: 192.0.2.51
```

순서를 지킨다.

1. **Service 쪽 내부 경로와 출발지 허용 목록을 연다.** 도달 확인은 TLS 연결만 보고 허용 목록 등록 여부는 판정하지 못하므로 여기서 직접 확인한다.
2. **Service Address Pin을 선언하고 설정만 재적용을 돈다.** 먼저 `--check --diff`로 바뀔 블록을 본다(도달 확인은 읽기 전용이라 `--check`에서도 돌아 실패할 선언이 미리 드러난다).
   이름·주소 조합으로 TLS 연결이 안 되면 그 호스트는 쓰지 않고 실패한다. 여기서 멈춘다.
3. **수집·백업을 확인한다.** 수집 건수가 끊기지 않았는지, 다음 백업 스냅샷이 생기는지 본다. 에이전트는 이름을 연결마다 다시 풀어 재기동하지 않는다.
4. **Endpoint를 내부 주소·경유지로 바꾼다.** 열린 문제가 있다. 지금 `tcp_check` 대상 목록은 ssh Endpoint의 주소·포트를 그대로 쓰고 `via`를 보지 않는다.
   Endpoint를 내부 주소와 경유지로 바꾸면 공인 쪽 검사 호스트가 그 내부 주소에 닿지 못해 Unreachable Host 오탐이 난다.
   **4단계 전에** 경유 Endpoint를 대상에서 뺄지, 경유지에서 검사할지를 별도 이슈로 정한다(`docs/adr/0005-tcp-check-reachability.md`).
5. **공인 IP를 내린다.**

- **되돌리기**: `host_agents_service_address_pins`를 빈 목록(`[]`)으로 하고 다시 적용한다. 마커 블록만 지워지고 다른 줄은 그대로다. 선언을 아예 안 둔 호스트는 hosts 파일을 건드리지 않는다.
- **Service 주소가 바뀔 때**: hosts 블록이 DNS를 가리므로 같은 변수의 `address`를 고쳐 설정만 재적용을 돈다(변경도 같은 도달 확인을 거친다). 고치지 않으면 옛 주소로 계속 접속한다.
- 설치와 설정·설정만 재적용 템플릿 모두 이 단계를 포함한다. 명세는 `docs/spec/service_address_pin.md`.
