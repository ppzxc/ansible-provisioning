# monitoring 롤: 수집 에이전트 현대 경로 (MON-*)

수집 에이전트(`otelcol-contrib`)를 다루는 롤 `ppzxc.provisioning.monitoring`. 현대 경로(modern: RHEL 8+/Ubuntu)의 OS 프로브(`MON-020~029`, `MON-039`),
입력 해석(`MON-030~038`), 기존 exporter 정리(`MON-011~015`), 설치(`MON-001~003`, `MON-054`, `MON-061`), 설정(`MON-004*`, `MON-060~065`, `MON-068`),
기동(`MON-005`, `MON-006`, `MON-066`)을 갖는다. CentOS 6/7 raw 경로(`MON-100~122`, `MON-200~216`, 아래 "CentOS 6/7 raw 경로")를 갖는다. 서버 도달성 대상(`MON-227~229`)과 OpenObserve 생존 타이머(`MON-219~226`)를 갖는다(아래 "검사 호스트 기능"). RAID·시각 동기 수집기(`MON-230~263`, 태그 `raid`·`time_sync`)와 그 출력 필드 고정 표(`MON-270~271`, [host_status_output.md](host_status_output.md))를 갖는다.
태스크 파일: `roles/monitoring/tasks/{main,probe,agents_input}.yml`. 규칙 구현: `plugins/module_utils/host_agents_{inputs,probe}.py`(필터 `ppzxc.provisioning.host_agents_*`).

## 공용 배포 태스크 (`roles/agent_binary`)

바이너리 전달 태스크 `MON-040~056`은 롤 `ppzxc.provisioning.agent_binary`(`tasks_from: deliver | switch`)에 있고 backup 롤이 같은 태스크와 같은 버전 표·체크섬
(`roles/agent_binary/vars/main.yml`의 `host_agents_versions`·`host_agents_checksums`, BAK-001)을 읽는다. 호출 방법: 변수 `_deliver_agent`·`_deliver_binary`·`_deliver_version`·
`_deliver_url`·`_deliver_sha256`·`_deliver_handler`(선택 `_deliver_format: bz2`)를 넘긴다. monitoring은 meta 의존성으로 같은 상수를 본다.

## 태그와 실행 규칙

- `agents_install`: 설치(바이너리 전달, 사용자·디렉터리, 유닛, symlink 전환, 서비스 기동). `agents_config`: 설정·시크릿 파일만 다시 쓴다(바이너리 설치 없음). `otel`: 둘 다.
- 프로브와 입력 해석은 `always`라 `--tags` 실행에서도 먼저 돈다. 모든 otel 블록은 `enable_otelcol`(기본 true)과 `host_agents_os_path == 'modern'`이 조건이다. 대상 호스트는 수집과 백업을 모두 받으므로(부분 설치 없음)
  `enable_otelcol`은 시험·molecule이 수집 단계만 끌 때 쓰는 스위치이고, 꺼지면 모든 otel 블록을 건너뛰고 수집 토큰(`ingest_token`)도 요구하지 않는다.
- 설정 파일은 새 바이너리의 `validate`를 통과한 뒤에만 쓰이고(`MON-004-CONF`), symlink 전환(`MON-054`)과 재시작 핸들러는 그 뒤다. 재시작은 핸들러 한 번이다.
- 로컬 인벤토리 모드(변수 `host_agents_openbao` 없음)에서는 접속 해석 플레이가 돌지 않으므로 `MON-020`(프로비저닝 확인)을 건너뛰고 인벤토리 접속을 그대로 믿는다.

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

## 컨테이너 로그 레벨 매핑

`otel_container_logs`가 켜진 호스트의 컨테이너 JSON 로그는 `level`(없으면 `log.level`) 값을 소문자로 비교해 아래 표대로 severity로 올린다(`filelog/containers`의 `severity_parser`).
**이 표가 단일 출처다.** 수집기 렌더링의 `error`·`fatal` 단어는 이 표와 같아야 하고(테스트가 비교한다), 한쪽만 바꾸면 알림이 조용히 어긋난다.

| severity | 레벨 단어 |
|---|---|
| `trace` | `trace` |
| `debug` | `debug` |
| `info` | `info` |
| `warn` | `warn`, `warning` |
| `error` | `error`, `err`, `severe` |
| `fatal` | `fatal`, `critical`, `panic`, `dpanic` |

출처: OpenObserve Config의 컨테이너 오류 알림 SQL이 같은 목록(`error`·`fatal` 행의 단어 전부)을 `WHERE lower(severity) IN ('error','err','severe','fatal','critical','panic','dpanic')`로 쓴다.
OpenObserve Config 쪽은 이 표를 출처로 적고 자기 SQL을 검사한다(infra-automation 쪽 변경은 별도 이슈).

## CentOS 6/7 raw 경로 (Raw Provisioning Path)

python3가 없는 CentOS 6/7(`legacy_el6`, `legacy_el7`)은 AnsiballZ 모듈을 쓸 수 없어 모든 원격 작업이 `ansible.builtin.raw`다(ADR-0005, ADR-0006 §2.8~2.9). modern과 같은 템플릿을 컨트롤러에서
렌더링해 쓰기·검증·이동 헬퍼로 올리고, 바이너리는 컨트롤러가 검증·캐시한 추출본을 `scp`로 올린 뒤 원격 `sha256sum`으로 비교한다. 진입은 `roles/monitoring/tasks/legacy.yml`(`host_agents_is_legacy`일 때 `main.yml`이 import).

- **경로 선택**: 프로브(`MON-021`)가 읽은 `/etc/redhat-release`의 메이저 버전 6/7이면 raw 경로다(`MON-022`). 인벤토리 변수 `raw_provisioning_path`(참/거짓)가 있으면 자동 판별보다 우선하고, 참인데 릴리스가 CentOS 6/7이 아니면 짐작하지 않고 실패한다.
  `playbooks/common/detect_raw_path.yml`은 같은 규칙을 다른 플레이용 사실(`_raw_path_effective`)로 내놓는다.
- **버전 행**: CentOS 6은 `host_agents_versions.legacy_el6`(otelcol-contrib 0.119.0)을, 그 밖은 `default` 행을 쓴다. 두 행과 체크섬은 `agent_binary` 롤의 표 한 곳이다(BAK-001). 만료일 `2027-12-31`이 지나면 `MON-110`이 경고만 낸다.
- **`--check`**: 읽기 전용 프로브(`MON-100`·`MON-101`)만 실행하고 변경 태스크는 건너뛴다. 변경 예정은 diff와 요약으로만 보이고(`MON-102`·`MON-103`·`MON-107`), 시크릿 내용은 출력하지 않는다.
- **멱등**: 원격 해시·모드·소유자가 같으면 `ok`이고 재시작·업로드가 없다. 두 번째 실행은 `changed=0`이다.
- **번호 대역**: CentOS 6 전용만 `MON-1xx`(`MON-110~122`), 두 OS 공유·CentOS 7 전용은 `MON-2xx`. 공용 raw 헬퍼는 번호를 유지한다(파일 전달 `MON-100~109`, 설치 디렉터리·스모크·symlink `MON-210~212`).
- **공용 헬퍼(백업·Service Address Pin 재사용)**: 규칙 `plugins/module_utils/raw_provisioning.py`(필터 `ppzxc.provisioning.raw_*`), 파일 전달 롤 `ppzxc.provisioning.raw_provisioning`(`tasks_from: upload`, 입력 `_raw_dest`·`_raw_owner`·`_raw_group`·`_raw_mode`·`_raw_content` 또는 `_raw_src`+`_raw_sha256`, 선택 `_raw_validate`·`_raw_secret`·`_raw_handler`),
  바이너리 전달·교체 `ppzxc.provisioning.agent_binary`(`tasks_from: raw_deliver | raw_switch`, 변수는 modern `deliver`와 같다).
  공용 롤 안의 `role_path`는 그 롤이므로 호출 롤의 템플릿 경로는 호출 쪽 사실로 넘긴다(monitoring은 `_monitoring_role_path`).
- **카나리 런북**: 첫 CentOS 6/7 호스트에 실제로 적용하기 전에 `ansible -m raw -a 'cat /etc/redhat-release' <host>`로 접속(CentOS 6 OpenSSH 5.3은 `ssh-rsa`만 지원)을 확인하고, `--check --diff`로 `MON-102/103/107` 출력을 본 뒤 한 대에 적용하고 재실행해 `changed=0`을 확인한다.
  `scp` 업로드(`MON-104`)는 대상 `sshd`의 sftp 서브시스템이 필요하고, 키 없는 호스트는 컨트롤러에 `sshpass`가 있어야 한다(`MON-109`).

## 검사 호스트 기능 (서버 도달성 · OpenObserve 생존 타이머)

변수 `host_agents_o2_health_checker`(기본 빈 값, 호스트명 하나)가 가리키는 **검사하는 쪽 호스트에만** 붙는다. 비어 있으면 어느 호스트에도 붙지 않는다.

- `tcp_check`(서버 도달성) 대상은 로스터 전체(호스트별 `enabled`이면서 `tcpcheck`인 호스트, 우선순위는 env > OpenBao Asset 문서 `host_agents.tcpcheck` > 인벤토리 그룹 `tcpcheck_excluded`, 기본 포함 — `HAG-006`)의 ssh Endpoint
  (`inventory/assets/<관리번호>/endpoints`의 `ssh` 주소·포트)로 만든다. 실행 범위(`target_hosts`)와 무관하다: 한 대만 돌려도 목록은 전체다. Endpoint 문서가 없는 호스트는 경고와 함께
  빠지고 22나 호스트명으로 짐작하지 않는다. 문서는 있는데 `ssh`가 없거나 주소·포트가 잘못되면, 또 OpenBao 조회가 실패하면(403 등) 그 자리에서 중단한다.
  `via` Endpoint는 주소를 그대로 쓴다(해석하지 않는다).
- OpenObserve 생존 타이머(`openobserve-health.timer`)는 5분마다 `OpenObserve /healthz`를 확인하고, 실패하면 OpenBao `secrets/services/alert/notify`의 `url`(선택 `token`·`auth_header`,
  헤더 이름은 `auth_header` 또는 인벤토리 `o2_health_auth_header`이고 기본값은 없다)로 OpenObserve를 거치지 않고 P1을 직접 보낸다. 같은 장애는 `o2_health_renotify_minutes`(기본 60)마다만 다시 통지하고 복구 통지는 없다.
  검사 호스트가 modern 경로가 아니면 조용히 건너뛰지 않고 중단한다(`MON-219`).
- 규칙 구현: `plugins/module_utils/host_agents_tcpcheck.py`(필터 `ppzxc.provisioning.host_agents_tcpcheck_targets`), `files/openobserve-health-check.sh`, `templates/openobserve-health.{env,service,timer}.j2`.
  렌더링 결과는 infra-automation(68f1421cae06) 골든과 같다(`tests/golden/o2_health/`, 생성기 `scripts/golden/render_o2_health.py`).

## 태스크

| ID | 태스크 이름 | 모듈 | 멱등성·비고 |
|---|---|---|---|
| `MON-030` | `Read the agents documents (OpenBao when the host_agents_openbao block exists, else local inventory variables)` | `ansible.builtin.set_fact` | 읽기 전용. `check_mode: false`, `no_log`. OpenBao 오류는 `errors='warn'`로 경로·상태만 경고한다 |
| `MON-031` | `Assert every agents document was read and carries its declared required keys` | `ansible.builtin.assert` | 읽기 전용. 문서 없음·필수 키 누락의 이름만 낸다(값 없음) |
| `MON-032` | `Resolve the agents inputs (Asset clause + secrets + shared services)` | `ansible.builtin.set_fact` | 순수 함수(`no_log`) |
| `MON-033` | `Merge agents inputs with the standard lists` | `ansible.builtin.set_fact` | 순수 함수(비밀 미포함) |
| `MON-034` | `Assert agents inputs are valid before any change` | `ansible.builtin.assert` | 읽기 전용. 오류가 있으면 check 모드에서도 실패 |
| `MON-035` | `Set agents secrets as host facts` | `ansible.builtin.set_fact` | 순수 함수(`no_log`) |
| `MON-001` | `Create otelcol system group` | `ansible.builtin.group` | All | 그룹 존재 시 `ok` |
| `MON-002` | `Create otelcol system user` | `ansible.builtin.user` | All | 유저 존재 시 `ok` |
| `MON-003` | `Deliver pinned OpenTelemetry Collector Contrib binary` | `ansible.builtin.include_role (agent_binary)` | RHEL 7+, Debian | 버전 디렉터리 존재/symlink 일치 시 `ok` (`creates:` 없음 — 버전 상향 시 롤아웃) |
| `MON-004` | `Deploy OpenTelemetry Collector Contrib configuration (Hostmetrics & Log Pipeline)` | `ansible.builtin.template` | RHEL 7+, Debian | Checksum 비교 (`otelcol-contrib.yaml.j2`) |
| `MON-004-CONF` | `Deploy OpenTelemetry Collector configuration` | `ansible.builtin.template` | modern | Checksum 비교(`otelcol-contrib.yaml.j2`). 새 버전 바이너리의 `validate`를 통과해야 쓴다. 변경 시 `Restart otelcol-contrib` 핸들러. 골든: 같은 입력의 렌더링이 infra-automation 결과와 바이트까지 같다(`tests/golden/otelcol/`) |
| `MON-004-DIR` | `Ensure OpenTelemetry configuration directory exists` | `ansible.builtin.file` | modern | 디렉터리 존재 시 `ok` (`0750`, root:otelcol) |
| `MON-005` | `Create systemd service for otelcol-contrib` | `ansible.builtin.template` | Systemd OS | 파일 내용 일치 시 `ok` |
| `MON-005-SYSV` | `Create SysVinit service script for otelcol-contrib` | `ansible.builtin.template` | systemd가 아닌 modern | 파일 내용 일치 시 `ok` (SysV init 스크립트) |
| `MON-006` | `Ensure otelcol-contrib service is started and enabled` | `ansible.builtin.service` | All | 서비스 기동 상태면 `ok` |
| `MON-011` | `Stop and disable legacy node_exporter service` | `ansible.builtin.systemd` | Systemd OS | 서비스 중지/비활성화 시 `ok` |
| `MON-012` | `Remove legacy node_exporter systemd unit file` | `ansible.builtin.file` | Systemd OS | 파일 부존재 시 `ok` |
| `MON-013` | `Remove legacy node_exporter binary` | `ansible.builtin.file` | All | 바이너리 부존재 시 `ok` |
| `MON-014` | `Remove legacy node_exporter user` | `ansible.builtin.user` | All | 유저 부존재 시 `ok` |
| `MON-015` | `Remove legacy node_exporter group` | `ansible.builtin.group` | All | 그룹 부존재 시 `ok` |
| `MON-020` | `Assert host was provisioned by site.yml (or opted in to password-auth install)` | `ansible.builtin.assert` | All | 읽기 전용. 로컬 인벤토리 모드(`host_agents_openbao` 없음)는 건너뛴다 (SSH 키 접속 가능 호스트이거나 선택된 ssh Endpoint에 `identity`가 없고 Credential 자신의 비밀번호로 로그인해 `_connection.password_auth_exception`이 참인 호스트만 통과) |
| `MON-021` | `Probe OS release and architecture from target host (raw, read-only)` | `ansible.builtin.raw` | All | `changed_when: false`, `check_mode: false` |
| `MON-022` | `Classify OS path and set host_agents_os facts from probe` | `ansible.builtin.set_fact` | All | 프로브 결과 순수 함수. |
| `MON-023` | `Check /usr/bin/python3 exists on modern path (raw, read-only)` | `ansible.builtin.raw` | modern | `changed_when: false`, `check_mode: false` |
| `MON-024` | `Gather facts on modern path` | `ansible.builtin.setup` | modern | 읽기 전용 |
| `MON-025` | `Warn when the host timezone could not be read (falling back to the timezone variable)` | `ansible.builtin.debug` | All | 읽기 전용 (Probe가 `/etc/localtime` 링크·`/etc/sysconfig/clock`에서 타임존을 읽지 못한 호스트에만 WARN, `timezone` 변수(기본 `Asia/Seoul`)로 대체) |
| `MON-026` | `Install python3 on modern path when absent` | `ansible.builtin.raw` | modern | 부재 시에만 실행 (check 모드 스킵) |
| `MON-027` | `Assert python3 is available on modern path` | `ansible.builtin.assert` | modern | 읽기 전용 |
| `MON-029` | `Warn that this host is installed through the password-auth exception (ISMS evidence)` | `ansible.builtin.debug` | All | 읽기 전용 (비밀번호 예외로 통과한 호스트에만 `PASSWORD-AUTH-EXCEPTION` 경고를 남김) |
| `MON-036` | `Build and validate the resource attributes of this host` | `ansible.builtin.set_fact` | All | 순수 함수 (프로브 값 + 인벤토리 `ip` + `host_agents_environment`) |
| `MON-037` | `Assert the resource attributes are valid before any change` | `ansible.builtin.assert` | All | 읽기 전용 (환경 누락·허용 밖 값이면 check 모드에서도 실패) |
| `MON-038` | `Warn about resource attributes left out for this host` | `ansible.builtin.debug` | All | 읽기 전용 (`host.id`/`host.ip`가 없는 호스트에만 WARN) |
| `MON-039` | `Set host_agents_conntrack fact from probe` | `ansible.builtin.set_fact` | All | 프로브 결과 순수 함수. 프로브가 커널 conntrack 파일(count·max)을 읽기만 하고 `host_agents_conntrack` fact를 만든다. 참인 호스트의 설정에서만 `system.network.conntrack.count/.max`가 켜진다(스위치 없음, modern·raw 공통) |
| `MON-040` | `Ensure controller cache directories exist` | `ansible.builtin.file` | controller | 디렉터리 존재 시 `ok` |
| `MON-041` | `Download pinned release tarball on the controller and verify SHA256` | `ansible.builtin.get_url` | controller | `checksum: sha256:<Git 고정값>` 일치 시 `ok`, 불일치 시 실패 |
| `MON-042` | `Extract the binary into the controller cache` | `ansible.builtin.unarchive` | controller | `creates` (버전×아키텍처별 캐시) |
| `MON-043` | `Read the extracted binary SHA256 on the controller` | `ansible.builtin.stat` | controller | 읽기 전용 |
| `MON-044` | `Read the current install symlink on the host` | `ansible.builtin.stat` | All | 읽기 전용 |
| `MON-045` | `Show planned version change` | `ansible.builtin.debug` | All | 읽기 전용 (버전 변경 표시; check 모드 diff는 MON-051 symlink diff) |
| `MON-046` | `Ensure versioned install directory exists` | `ansible.builtin.file` | All | 디렉터리 존재 시 `ok` |
| `MON-047` | `Push the verified binary into the versioned directory` | `ansible.builtin.copy` | All | 체크섬 비교 |
| `MON-048` | `Read the pushed binary SHA256 on the host` | `ansible.builtin.stat` | All | 읽기 전용, `check_mode: false` |
| `MON-049` | `Assert the pushed binary matches the SHA256 of the verified tarball binary` | `ansible.builtin.assert` | All | 읽기 전용 (불일치 시 호스트 실패, symlink 불변) |
| `MON-050` | `Preserve a pre-existing regular-file binary before the first symlink switch` | `ansible.builtin.copy` | All | `force: false`; 일반 파일 바이너리가 있을 때만 `legacy-<binary>`로 보존 |
| `MON-051` | `Point the install symlink at the new version` | `ansible.builtin.file` | All | symlink 일치 시 `ok`; 변경 시 `Restart otelcol-contrib` 핸들러 |
| `MON-052` | `Find installed version directories` | `ansible.builtin.find` | All | 읽기 전용, `check_mode: false` |
| `MON-053` | `Prune versions older than the previous one` | `ansible.builtin.file` | All | 현재 + 직전 1개만 보존(재실행에도 직전 유지) |
| `MON-054` | `Switch otelcol-contrib install symlink to the delivered version` | `ansible.builtin.include_role (agent_binary)` | All | 설정 검증 후 symlink 교체 (`MON-051`~`053`) |
| `MON-055` | `Decompress the single-file bz2 release into the controller cache` | `ansible.builtin.shell` | controller | `creates` + `.part` 임시 파일 후 `mv`(부분 파일 방지); `_deliver_format: bz2`(restic)일 때만 |
| `MON-056` | `Make the decompressed binary executable in the controller cache` | `ansible.builtin.file` | controller | 모드 비교 (`0755`), `_deliver_format: bz2`일 때만 |
| `MON-060` | `Assert OpenObserve endpoint is configured without a trailing slash` | `ansible.builtin.assert` | modern | 읽기 전용 (비어 있거나 끝 슬래시면 호스트 실패) |
| `MON-061` | `Ensure otelcol persistent storage directory exists (filelog checkpoints and log queue)` | `ansible.builtin.file` | modern | 디렉터리 존재 시 `ok` |
| `MON-062` | `Detect rsyslog (journald is collected only where rsyslog is absent)` | `ansible.builtin.stat` | modern | 읽기 전용, `check_mode: false` (`/usr/sbin`·`/sbin`) |
| `MON-063` | `Ensure otelcol secrets directory exists` | `ansible.builtin.file` | modern | 디렉터리 존재 시 `ok` (`0700`) |
| `MON-064` | `Decide whether the journald receiver is needed` | `ansible.builtin.set_fact` | modern | 순수 함수 |
| `MON-065` | `Deploy otelcol secrets env file (0600, no_log, no diff)` | `ansible.builtin.template` | modern | Checksum 비교 (`no_log`, `diff: false`) |
| `MON-066` | `Reload systemd units when the otelcol unit changed` | `ansible.builtin.systemd` | modern | 유닛 변경 시에만 실행 (`daemon_reload`) |
| `MON-067` | `Look up the docker socket group (only when docker metrics are enabled)` | `ansible.builtin.getent` | modern | 읽기 전용, `check_mode: false` (그룹이 있으면 `MON-002`가 otelcol을 추가) |
| `MON-068` | `Remove the obsolete rsyslog container rule (container logs are read from json-file)` | `ansible.builtin.file` | modern | 파일이 없으면 `ok` (이전 journald 드라이버 구현이 둔 규칙만 제거, 변경 시 `Restart rsyslog` 핸들러) |
| `MON-072` | `Remove the legacy docker.service.wants link of the otelcol unit` | `ansible.builtin.file` | modern | 링크가 없으면 `ok`, 있으면 제거(옛 GitHub 조직 웹훅 수신기), systemd만 |
| `MON-073` | `Reload systemd units when the docker.service.wants link changed` | `ansible.builtin.systemd` | modern | 링크가 바뀐 때만 실행 (`daemon_reload`) |
| `MON-100` | `Probe remote hash and mode of the target file (raw, read-only)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | `changed_when: false`, `check_mode: false` (ADR-0005 sentinel 입력) |
| `MON-101` | `Read the remote file for the check-mode diff (raw, read-only, never for secrets)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | 읽기 전용, `check_mode: false`, check 모드·비시크릿 파일에서만 실행 |
| `MON-102` | `Show controller-rendered vs remote diff in check mode (secret files excluded)` | `ansible.builtin.debug` | legacy_el6, legacy_el7 | 읽기 전용 (unified diff 출력, 시크릿 env 제외) |
| `MON-103` | `Report a secret file change in check mode without its content` | `ansible.builtin.debug` | legacy_el6, legacy_el7 | 읽기 전용 (내용 없이 변경 예정 여부만 출력) |
| `MON-109` | `Assert sshpass and a password are available for a keyless upload` | `ansible.builtin.command` | legacy_el6, legacy_el7 | 읽기 전용 (`sshpass -V`, `check_mode: false`, SSH 키가 없을 때만. `sshpass`가 없거나 비밀번호가 비어 있으면 업로드 전에 호스트 실패) |
| `MON-104` | `Upload the pinned binary to a staging path with scp from the controller` | `ansible.builtin.command` | legacy_el6, legacy_el7 | 원격 sha256/mode sentinel 불일치 시에만 실행, check 모드 스킵, 실패 시 진단을 위해 `no_log` 없음(키 파일 경로만 노출, 내용 아님) |
| `MON-105` | `Verify the staged binary against the pinned SHA256 and install it atomically (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | 원격 sha256/mode sentinel 불일치 시에만 실행, 해시 불일치 시 실패(대상 불변), check 모드 스킵 |
| `MON-106` | `Push the small file via write-temp/validate/move (raw, base64)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | ADR-0005 sentinel (`raw_push_changed`), check 모드 스킵, 시크릿은 `no_log` |
| `MON-107` | `Report the planned binary upload in check mode` | `ansible.builtin.debug` | legacy_el6, legacy_el7 | 읽기 전용 (check 모드에서만, 변경 예정 여부 출력) |
| `MON-108` | `Remove the staged upload after a failed upload or install (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | rescue 전용 (`rm -f` 스테이징 파일 후 실패 유지, `changed_when`/`failed_when` 선언) |
| `MON-110` | `Warn when the legacy_el6 version row is past its expiry date` | `ansible.builtin.debug` | legacy_el6 | 읽기 전용, `tags: [always]`. `host_agents_today`(vars, 컨트롤러 UTC) > `host_agents_version_expiry.legacy_el6`(2027-12-31)이면 `host_agents_warn` 필터로 실제 Ansible `[WARNING]`을 출력(실패 아님) |
| `MON-114` | `Disable the journald receiver on CentOS 6 (no journald)` | `ansible.builtin.set_fact` | legacy_el6 | 순수 함수 (CentOS 6에는 journald가 없어 항상 `false`) |
| `MON-119` | `Deploy SysV init script for otelcol-contrib (raw, runs as root)` | `ansible.builtin.import_role (raw_provisioning)` | legacy_el6 | sentinel (`/etc/init.d/otelcol-contrib`, `0755`, `bash -n` 검증). root 실행, secrets env를 `set -a`로 적재, `start`는 stdin(`</dev/null`)·stdout·stderr를 모두 끊어 raw 세션을 붙잡지 않음. 변경 시 `Restart otelcol-contrib (raw)`(CentOS 6은 `service … restart`, 직후 `MON-216` 생존 확인). init `start`는 `setsid`로 세션·제어 터미널과 분리해(pty 세션 종료 시 SIGHUP 경쟁 방지, nohup 폴백 없음) 기동하고, 기동 후 `otelcol_sysv_start_grace`(3초) 뒤 PID가 죽어 있으면 로그 꼬리(20줄)와 함께 0이 아닌 종료코드, `stop`은 TERM 후 `otelcol_sysv_stop_timeout`(30초, pidfile은 `otelcol_sysv_pid_path`)까지 기다리고 KILL 뒤에도 소멸을 확인(못 하면 실패, `restart`는 거기서 중단) |
| `MON-121` | `Ensure otelcol-contrib is started and enabled via chkconfig (raw, sentinel)` | `ansible.builtin.raw` | legacy_el6 | `raw_sysv_service_cmd`: `service status` 실패 시에만 `start`, `chkconfig --list`에 `3:on`이 없을 때만 `chkconfig --add` + `on` |
| `MON-122` | `Deploy logrotate configuration for the collector log on CentOS 6 (raw)` | `ansible.builtin.import_role (raw_provisioning)` | legacy_el6 | sentinel (`/etc/logrotate.d/otelcol-contrib`, `0644`). `/var/log/otelcol-contrib.log`(init 스크립트의 `LOGFILE`)을 `copytruncate`로 주간 회전(재시작 불필요, logrotate 3.7.8 호환 옵션만) |
| `MON-200` | `Assert OpenObserve endpoint is configured without a trailing slash` | `ansible.builtin.assert` | legacy_el6, legacy_el7 | 읽기 전용 (MON-060과 같은 조건) |
| `MON-201` | `Detect rsyslog (raw, read-only; journald is collected only where rsyslog is absent)` | `ansible.builtin.raw` | legacy_el7 | `changed_when: false`, `check_mode: false` (`/usr/sbin`·`/sbin`) |
| `MON-202` | `Decide whether the journald receiver is needed` | `ansible.builtin.set_fact` | legacy_el7 | 순수 함수 |
| `MON-203` | `Ensure otelcol persistent storage directory exists (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | `raw_dir_cmd` sentinel (경로·모드·소유자 일치 시 `ok`) |
| `MON-204` | `Ensure otelcol config and secrets directories exist (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | `raw_dir_cmd` sentinel (`0750`/`0700`, root) |
| `MON-206` | `Deploy otelcol secrets env file (raw, 0600, no_log, no diff)` | `ansible.builtin.import_role (raw_provisioning)` | legacy_el6, legacy_el7 | ADR-0005 sentinel(`raw_provisioning` 롤 `upload`), `_raw_secret`: check 모드에서도 내용 비노출, `no_log` |
| `MON-207` | `Deploy OpenTelemetry Collector configuration (raw, validated with the new binary)` | `ansible.builtin.import_role (raw_provisioning)` | legacy_el6, legacy_el7 | sentinel + 새 버전 바이너리 `validate`(임시 파일 검증 후 mv, `host_agents_version_row` 행). modern과 같은 템플릿 렌더링 결과(CentOS 6은 `sending_queue` legacy_el6 분기) |
| `MON-208` | `Deliver pinned OpenTelemetry Collector Contrib binary (raw)` | `ansible.builtin.include_role (agent_binary)` | legacy_el6, legacy_el7 | `host_agents_version_row` 행(CentOS 6은 v0.119.0) 컨트롤러 캐시 → scp 업로드, 원격 sha256sum(추출 바이너리 해시) 불일치 시에만 실행 (`MON-040`~`043`, `MON-100`~`108`, `MON-210`~`211`) |
| `MON-209` | `Switch otelcol-contrib install symlink to the delivered version (raw)` | `ansible.builtin.include_role (agent_binary)` | legacy_el6, legacy_el7 | 설정 검증 뒤 `MON-212` (스모크 테스트 실패 시 도달하지 않음) |
| `MON-210` | `Ensure the versioned install directory exists (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | `raw_dir_cmd` sentinel (`0755`) |
| `MON-211` | `Smoke-test the delivered binary on the host (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | `<binary> --version`(restic류는 `version`) 비정상 종료 시 호스트 실패, symlink 불변. check 모드 스킵 |
| `MON-212` | `Point the install symlink at the new version (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | `raw_switch_binary_cmd`: readlink 비교 후 원자적 교체, 일반 파일 바이너리는 `legacy-<binary>`로 보존, 현재+직전만 보존. 변경 시에만 핸들러 |
| `MON-213` | `Deploy systemd unit for otelcol-contrib (raw, runs as root)` | `ansible.builtin.import_role (raw_provisioning)` | legacy_el7 | sentinel. root 실행 + `NoNewPrivileges`/`ProtectSystem=full`/`ProtectHome`/`PrivateTmp`. 변경 시 `Reload systemd daemon (raw)` + `Restart otelcol-contrib (raw)` |
| `MON-214` | `Apply pending reload and restart before enabling` | `ansible.builtin.meta` | legacy_el6, legacy_el7 | 유닛/init 스크립트 변경 시에만 daemon-reload·재시작 (`flush_handlers`) |
| `MON-215` | `Ensure otelcol-contrib is enabled and started (raw, sentinel)` | `ansible.builtin.raw` | legacy_el7 | `raw_service_cmd`: `is-enabled`/`is-active` 확인 후에만 enable/start (systemd 219에는 `enable --now`가 없음) |
| `MON-216` | `Verify otelcol-contrib stayed alive after restart (raw)` | `ansible.builtin.raw` | legacy_el6, legacy_el7 | `Restart otelcol-contrib (raw)` 핸들러와 같은 topic을 listen하는 핸들러(`include_tasks`)가 재시작 뒤 `otelcol_alive_grace_seconds`(기본 5초) 대기 후 CentOS 6 `service status`, CentOS 7 `systemctl is-active`를 확인. 죽었으면 `start`를 1회 재시도·재확인하고, 그래도 죽어 있으면 로그 꼬리(`tail -n 20`/`journalctl -n 20`)와 함께 그 호스트만 실패(나머지 호스트는 계속). 변경이 없으면 핸들러가 돌지 않아 실행되지 않음(`changed=0` 유지), `changed_when: false`. 재시작 핸들러는 종료코드를 삼키고(`failed_when: false`) 실패 판정은 이 핸들러가 전담. EL7은 `activating`(auto-restart) 동안 대기 후 재확인. 기본값 근거는 `roles/monitoring/defaults/main.yml`. modern 경로는 대상 아님 |
| `MON-219` | `Assert the checker host uses the modern path so the health timer is not silently skipped` | `ansible.builtin.assert` | 순수 검사. 검사 호스트가 legacy이면 중단 |
| `MON-220` | `Assert the alert webhook URL is available for the health timer` | `ansible.builtin.assert` | 순수 검사. `alert/notify`의 `url` 형식과 헤더 이름 문자 집합. `token`이 있는데 `auth_header`·`o2_health_auth_header`가 모두 없으면 중단. 배포 전에 중단. 문서 읽기는 `no_log` |
| `MON-221` | `Ensure OpenObserve health config and state directories exist` | `ansible.builtin.file` | `0700`, 검사 호스트만 |
| `MON-222` | `Deploy the OpenObserve health check script` | `ansible.builtin.copy` | `0755` |
| `MON-223` | `Deploy the OpenObserve health env file (0600, no_log, no diff)` | `ansible.builtin.template` | `0600`, `no_log`, `diff: false`. 토큰은 문서에 있을 때만 |
| `MON-224` | `Deploy the OpenObserve health service and timer units` | `ansible.builtin.template` | `0644` |
| `MON-225` | `Reload systemd units when the OpenObserve health units changed` | `ansible.builtin.systemd` | 유닛이 바뀔 때만 |
| `MON-226` | `Ensure the OpenObserve health timer is enabled and running` | `ansible.builtin.systemd` | 이미 켜져 있으면 `ok` |
| `MON-227` | `Read the Endpoint document of every server from OpenBao (inventory/assets/<ns>/endpoints)` | `ansible.builtin.set_fact` | 읽기 전용. `check_mode: false`, 검사 호스트만 |
| `MON-228` | `Assert OpenBao answered every server Endpoint lookup` | `ansible.builtin.assert` | 순수 검사. 조회 실패(403 등)는 문서 경로·상태 코드와 함께 중단, 문서 없음은 통과 |
| `MON-229` | `Build the server reachability targets (address:port) from the ssh Endpoints` | `ansible.builtin.set_fact` | 순수 함수. 로스터 순서, 문서 없는 호스트는 경고와 함께 제외 |
| `MON-230` | `Ensure the Host Agents result and state directories exist (0755)` | `ansible.builtin.file` | `0755`, root, modern. 결과·상태 디렉터리 |
| `MON-231` | `Deploy the RAID status collector script (POSIX sh, read-only)` | `ansible.builtin.copy` | `0755`, root. 읽기 전용 POSIX sh 스크립트(해시는 골든과 같다) |
| `MON-232` | `Deploy logrotate configuration for raid.jsonl` | `ansible.builtin.template` | `0644`, root. 매일 회전, `create 0640 root root` |
| `MON-233` | `Deploy the RAID status cron.d schedule` | `ansible.builtin.template` | `0644`, root. 5분 주기 cron.d |
| `MON-234` | `Remove the RAID status cron.d schedule when the collector is disabled` | `ansible.builtin.file` | `enable_raid_status: false`이면 cron.d 파일 삭제(수집 중단) |
| `MON-240` | `Ensure the Host Agents result and state directories exist (raw, 0755)` | `ansible.builtin.raw` | legacy_el6, legacy_el7. `raw_dir_cmd` sentinel (`0755`) |
| `MON-241` | `Deploy the RAID status collector script (raw, POSIX sh, read-only)` | `ansible.builtin.import_role (raw_provisioning)` | legacy. sentinel, `0755` |
| `MON-242` | `Deploy logrotate configuration for raid.jsonl (raw)` | `ansible.builtin.import_role (raw_provisioning)` | legacy. sentinel, `0644` |
| `MON-243` | `Deploy the RAID status cron.d schedule (raw)` | `ansible.builtin.import_role (raw_provisioning)` | legacy. sentinel, `0644` |
| `MON-250` | `Ensure the Host Agents result directory exists (0755)` | `ansible.builtin.file` | `0755`, root, modern. 결과 디렉터리 |
| `MON-251` | `Deploy the time sync collector script (POSIX sh, read-only)` | `ansible.builtin.copy` | `0755`, root. 읽기 전용 POSIX sh 스크립트 |
| `MON-252` | `Deploy logrotate configuration for time-sync.jsonl` | `ansible.builtin.template` | `0644`, root. 매일 회전 |
| `MON-253` | `Deploy the time sync cron.d schedule` | `ansible.builtin.template` | `0644`, root. 5분 주기 cron.d |
| `MON-254` | `Remove the time sync cron.d schedule when the collector is disabled` | `ansible.builtin.file` | `enable_time_sync: false`이면 cron.d 파일 삭제 |
| `MON-260` | `Ensure the Host Agents result directory exists (raw, 0755)` | `ansible.builtin.raw` | legacy. `raw_dir_cmd` sentinel (`0755`) |
| `MON-261` | `Deploy the time sync collector script (raw, POSIX sh, read-only)` | `ansible.builtin.import_role (raw_provisioning)` | legacy. sentinel, `0755` |
| `MON-262` | `Deploy logrotate configuration for time-sync.jsonl (raw)` | `ansible.builtin.import_role (raw_provisioning)` | legacy. sentinel, `0644` |
| `MON-263` | `Deploy the time sync cron.d schedule (raw)` | `ansible.builtin.import_role (raw_provisioning)` | legacy. sentinel, `0644` |
| `MON-270` | RAID 수집기 출력 필드는 [host_status_output.md](host_status_output.md)의 고정 표와 같다 | `tests/test_host_status_output_table.py` |
| `MON-271` | 시각 동기 수집기 출력 필드는 [host_status_output.md](host_status_output.md)의 고정 표와 같다 | `tests/test_host_status_output_table.py` |
