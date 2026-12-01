# monitoring 롤: 수집 에이전트 현대 경로 (MON-*)

수집 에이전트(`otelcol-contrib`)를 다루는 롤 `ppzxc.provisioning.monitoring`. 현대 경로(modern: RHEL 8+/Ubuntu)의 OS 프로브(`MON-020~029`, `MON-039`),
입력 해석(`MON-030~038`), 기존 exporter 정리(`MON-011~015`), 설치(`MON-001~003`, `MON-054`, `MON-061`), 설정(`MON-004*`, `MON-060~065`, `MON-068`),
기동(`MON-005`, `MON-006`, `MON-066`)을 갖는다. CentOS 6/7 raw 경로(`MON-1xx`, `MON-2xx`)와 도달성·생존 타이머·RAID·시각 동기는 후속 티켓이 같은 ID로 이 표에 더한다.
태스크 파일: `roles/monitoring/tasks/{main,probe,agents_input}.yml`. 규칙 구현: `plugins/module_utils/host_agents_{inputs,probe}.py`(필터 `ppzxc.provisioning.host_agents_*`).

## 공용 배포 태스크 (`roles/agent_binary`)

바이너리 전달 태스크 `MON-040~056`은 롤 `ppzxc.provisioning.agent_binary`(`tasks_from: deliver | switch`)에 있고 backup 롤이 같은 태스크와 같은 버전 표·체크섬
(`roles/agent_binary/vars/main.yml`의 `host_agents_versions`·`host_agents_checksums`, BAK-001)을 읽는다. 호출 방법: 변수 `_deliver_agent`·`_deliver_binary`·`_deliver_version`·
`_deliver_url`·`_deliver_sha256`·`_deliver_handler`(선택 `_deliver_format: bz2`)를 넘긴다. monitoring은 meta 의존성으로 같은 상수를 본다.

## 태그와 실행 규칙

- `agents_install`: 설치(바이너리 전달, 사용자·디렉터리, 유닛, symlink 전환, 서비스 기동). `agents_config`: 설정·시크릿 파일만 다시 쓴다(바이너리 설치 없음). `otel`: 둘 다.
- 프로브와 입력 해석은 `always`라 `--tags` 실행에서도 먼저 돈다. 모든 otel 블록은 `enable_otelcol`(Host Agents Backup Only 그룹이 아닐 때)과 `host_agents_os_path == 'modern'`이 조건이라
  Backup Only 호스트에서는 모두 건너뛰고 수집 토큰(`ingest_token`)도 요구하지 않는다.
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
