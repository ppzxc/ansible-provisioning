# backup 롤: 백업 에이전트 현대 경로 (BAK-*)

백업 에이전트(`restic` + `resticprofile`)를 다루는 롤 `ppzxc.provisioning.backup`. 현대 경로(modern: RHEL 8+/Ubuntu)와 CentOS 6/7 raw 경로(legacy_el6, legacy_el7)를 갖는다.
호스트마다 RustFS(S3) 버킷 루트의 전용 repo에 일일 백업을 하고, 설치 끝에 등록 이벤트(`job=inventory`)를 OpenObserve `backup_logs`로 보낸다.
태스크 파일: `roles/backup/tasks/{main,legacy,host_key_policy,maintenance}.yml`. 중앙 Repo Maintenance(`BAK-070~BAK-090`)는 `playbooks/host_agents_maintenance.yml`이 컨트롤러에서 실행한다.

## 공용 배포 태스크와 버전 표 (BAK-001)

바이너리 전달·전환은 롤 `ppzxc.provisioning.agent_binary`(`tasks_from: deliver | switch`, `MON-040~056`)의 것을 쓰고, 버전·체크섬 표(`host_agents_versions`,
`host_agents_checksums`)는 그 롤의 `vars/main.yml` 한 곳에만 있다. backup 롤은 meta 의존성으로 같은 상수를 읽고 자기 표를 갖지 않는다(`BAK-001`이 고정 버전마다 체크섬이 있는지 확인).
restic은 단일 파일 `.bz2` 릴리스(`_deliver_format: bz2`), resticprofile은 self-update가 없는 빌드 tarball이다.

## 태그와 실행 규칙

- `agents_install`: 바이너리 전달, symlink 전환, 스케줄 활성화, repo 초기화(`BAK-050~052`), 등록 이벤트(`BAK-060~062`). `agents_config`: 자격증명·프로파일·훅·로그 회전 파일만 다시 쓴다.
  repo 초기화와 등록 이벤트는 `agents_config`에 속하지 않으므로 설정만 재적용하는 실행은 설치·init·이벤트를 하지 않는다. `backup`: 둘 다(백업 에이전트만 설치와 설정).
- 등록 이벤트의 컨트롤러 수집 자격(`host_agents_ingest_auth`: `username`·`password`)은 env(Extra variable) > OpenBao `secrets/services/openobserve/ingest`(`BAK-062`, OpenBao 모드) > 인벤토리 변수 순서로 정한다.
- 롤은 `playbooks/host_agents.yml`의 적용 플레이에서 `monitoring` 다음에 돈다(OS 프로브·입력 해석이 `always`로 먼저 끝나 있어야 한다). 수집 단계와 무관하므로
  수집 단계 스위치(`enable_otelcol`)가 꺼져 있어도 그대로 적용된다(수집 토큰은 요구하지 않는다).
- 프로파일은 새 resticprofile 바이너리의 `show`를 통과한 뒤에만 교체된다(`BAK-024`). 스케줄은 systemd timer(`Persistent=true`)이고 Rocky 8과 systemd가 아닌 호스트는 `cron.d`다.
- 호스트별 repo는 `s3:<rustfs_endpoint>/<rustfs_bucket>`(버킷 루트). 버킷은 호스트(액세스 키)마다 하나이며 규칙 `<rustfs_bucket_prefix>-<inventory_hostname>`(이름 규칙 밖인 호스트는 Asset 문서 `agents.backup.bucket`).
- 변수 이름은 infra-automation과 같다(ADR-0001): `backup_*`, `rustfs_*`, `o2_*`.

## 검증

- 단위: `tests/test_backup*.py`(템플릿 렌더링, 태스크를 떼어 로컬에서 실행, 진짜 restic이 있으면 repo 초기화·훅). 골든은 `tests/golden/backup/`.
- molecule `backup`(새 검증): Rocky 9 컨테이너(수집 단계 스위치 꺼짐)에 설치와 설정을 적용하고 S3 대신 로컬 repo(`backup_repository_override`, 테스트 전용)를 쓴다.
  두 번째 실행은 `changed=0`(repo를 다시 초기화하지 않는다)이고 verify가 타이머·symlink·프로파일·repo·백업 1회 결과를 본다. 등록 이벤트는 OpenObserve가 없어 끈다(`backup_inventory_event_enabled`).
- `agent_binary`의 전환(`switch`)은 호출자가 `_deliver_agent`·`_deliver_version`을 넘기면 그 바이너리의 경로를 다시 구한다. restic과 resticprofile을 연달아 전달한 뒤 각각 전환할 때 필요하다.

## 백업 표준

| 구분 | 경로 / 값 |
|---|---|
| 필수(제외 불가) | `/etc`, `/var/spool/cron`, `/usr/local/bin`, `/usr/local/etc`, `/usr/local/sbin` |
| 조건부 표준 | `/opt/services` (존재 시, `BAK-011`) |
| 제외 | `/home/*/.cache`, `**/node_modules`, `*.tmp`, `*.swp`, `/etc/restic/password`, `--exclude-caches` |
| 주기 | 1일 1회, 02:00–03:59 사이 `inventory_hostname` 시드 고정 분(`BAK-013`). 직전에 `unlock`(오래된 잠금만)하고 `backup` |
| 보존 정책 | daily 7, weekly 4, monthly 12 — 중앙 Repo Maintenance(`BAK-080`)가 호스트별 repo에 적용한다 |
| 잠금 | `retry-lock: 30m` |

호스트별 입력(Asset 문서 `agents.backup`): `extra_paths`, `exclude_paths`(필수 경로 제외 불가), `pre_hooks`, `sqlite_snapshots`, `etcd_snapshots`, `openbao_snapshot`. 시크릿(`restic_password`, RustFS 키)은 OpenBao Secret 문서에서 읽고 `no_log`다.

`extra_paths`에는 `/data/*/config` 같은 glob을 쓸 수 있다. 프로파일에 그대로 들어가고 resticprofile이 백업할 때마다 펼치므로, 배포 뒤에 만든 디렉터리도 재배포 없이 다음 백업에 들어간다.
맞는 디렉터리가 없어도 필수 경로가 있어 백업은 성공한다. 경로는 심볼릭 링크를 거치지 않는 실제 경로로 적는다.

### SQLite 스냅샷

입력 `backup_sqlite_snapshots`(SQLite 파일 절대 경로 목록)가 있는 호스트만 해당한다. 백업 직전(`run-before`, 시작 이벤트 다음·`pre_hooks` 앞)에 스크립트가 각 파일을 sqlite3 online backup으로
`/var/backups/host-agents-sqlite/`에 스냅샷으로 만들고 그 디렉터리를 백업한다. 스냅샷이 실패하면 백업 결과도 `success=false`로 남는다. `sqlite3`가 없으면 백업 파일을 쓰기 전에 멈춘다(`BAK-028`).
RHEL에는 `/var/backups`가 없어 샌드박스(`ProtectSystem=strict`)가 읽기 전용이 되므로 디렉터리를 미리 만든다(`BAK-032`). 입력이 없는 호스트는 프로파일·유닛·파일이 바뀌지 않는다.

### etcd 스냅샷

입력 `backup_etcd_snapshots`(Asset 문서 `agents.backup.etcd_snapshots: [{container: <이름>}]`)가 있는 호스트만 해당한다. SQLite 스냅샷 다음에 스크립트가 각 컨테이너와 같은 이미지로 임시 컨테이너를 띄워
`etcdctl snapshot save`로 만들고 `etcdutl snapshot status`로 검증해 `/var/backups/host-agents-etcd/<컨테이너>.etcd-snapshot`에 둔다. 실패하면 백업 결과도 `success=false`로 남는다.
호스트에 etcd 도구를 설치하지 않으며 이미지에 `etcdctl`과 `etcdutl`(3.5 이상)이 있어야 한다. 인증·TLS를 켠 etcd와 CentOS 6/7(`BAK-223`)은 지원하지 않는다.
복원은 같은 이미지의 `etcdutl snapshot restore <파일> --data-dir <새 디렉터리>`로 한다.

### OpenBao 스냅샷

Asset 문서 `agents.backup.openbao_snapshot: {url: https://<주소>}`가 있는 호스트만 해당한다. 스크립트가 전용 AppRole로 로그인해 `sys/storage/raft/snapshot`을 받고, 안에 든 체크섬을 확인한 뒤
`/var/backups/host-agents-openbao/openbao.snap`에 둔다. 실패하면 백업 결과도 `success=false`로 남는다. 로그인 값은 `secrets/assets/<호스트>/agents`의 `openbao_snapshot_role_id`·`openbao_snapshot_secret_id`이고 `/etc/restic/env`(0600)로 전달한다.

이 API는 OpenBao의 **최상위 namespace**에만 있어서 정책과 AppRole을 최상위 관리자가 한 번 만든다. 권한은 `sys/storage/raft/snapshot`의 `read`뿐이고, 토큰은 5분짜리 batch, `secret_id`는 만료 없이 두되(만료되면 백업이 멈춘다) `secret_id_bound_cidrs`·`token_bound_cidrs`로 그 호스트만 허용한다.
출발지는 OpenBao가 실제로 보는 주소로 적는다(같은 호스트의 컨테이너라면 Docker 네트워크의 게이트웨이 주소일 수 있다).

복원은 `bao operator raft snapshot restore -force openbao.snap`이고, 그 뒤 **스냅샷을 만든 OpenBao의 unseal key**로 열어야 한다. unseal key와 이 호스트의 `restic_password`는 서버 밖에도 보관한다.

### 호스트 키 정책 (`BAK-220`)

호스트 서비스 계정은 `roles/backup/files/host-key-policy.json`의 정책(객체 Get/Put·멀티파트 중단, `locks/*`에 한정한 `s3:DeleteObject`)만 가진다. 이 파일이 단일 출처이고
`BAK-220`(`tasks/host_key_policy.yml`)과 `tests/test_backup_host_key_policy.py`가 삭제 허용 범위를 지킨다. `forget`/`prune`은 중앙 유지보수 키만 한다.

## 태스크 매트릭스

태스크 이름은 `[ID] 이름`이고 검증은 `tests/`의 `@pytest.mark.spec("ID")`와 1:1이다. 렌더링 결과(`BAK-024` 등)는 골든(`tests/golden/backup/`, `scripts/golden/render_backup.py`)도 본다.

| ID | 태스크 | 검증 |
|---|---|---|
| `BAK-001` | `Assert the shared Host Agents version table (from agent_binary) pins restic and resticprofile` | `tests/test_backup_role.py` |
| `BAK-003` | `Deliver pinned restic binary` | `tests/test_backup_role.py` |
| `BAK-004` | `Deliver pinned resticprofile binary` | `tests/test_backup_role.py` |
| `BAK-010` | `Assert RustFS endpoint and bucket are configured` | `tests/test_backup_role.py` |
| `BAK-011` | `Check which conditional standard backup paths exist` | `tests/test_backup_role.py` |
| `BAK-012` | `Derive repository, source list, excludes and schedule` | `tests/test_backup.py`, `tests/test_backup_role.py` |
| `BAK-013` | `Derive the scheduled hour/minute and run command` | `tests/test_backup.py` |
| `BAK-020` | `Ensure restic config directory exists (0700)` | `tests/test_backup.py` |
| `BAK-021` | `Ensure restic cache directory exists (0700)` | `tests/test_backup_role.py` |
| `BAK-022` | `Deploy restic credentials env file (0600, no_log, no diff)` | `tests/test_backup.py` |
| `BAK-023` | `Deploy restic repository password file (0600, no_log, no diff)` | `tests/test_backup.py` |
| `BAK-024` | `Deploy resticprofile profile (validated with resticprofile show)` | `tests/test_backup.py`, `tests/test_backup_golden.py` |
| `BAK-025` | `Ensure backup result directories exist (log 0755, state 0755)` | `tests/test_backup_role.py` |
| `BAK-026` | `Deploy the backup result hook (POSIX sh, one JSON line per run)` | `tests/test_backup.py` |
| `BAK-027` | `Deploy logrotate configuration for backup.jsonl` | `tests/test_backup.py` |
| `BAK-028` | `Fail before the backup files are written when sqlite3 is missing on a host that uses backup_sqlite_snapshots (read-only probe)` | `tests/test_backup_sqlite_snapshot.py` |
| `BAK-029` | `Deploy the SQLite snapshot script (POSIX sh, run-before hook)` | `tests/test_backup_sqlite_snapshot.py` |
| `BAK-030` | `Switch restic install symlink to the delivered version` | `tests/test_backup_role.py` |
| `BAK-031` | `Switch resticprofile install symlink to the delivered version` | `tests/test_backup_role.py` |
| `BAK-032` | `Ensure the SQLite snapshot directory exists (0700; also creates /var/backups on hosts that lack it)` | `tests/test_backup_sqlite_snapshot.py` |
| `BAK-033` | `Fail before the backup files are written when an etcd container in backup_etcd_snapshots is not running (read-only probe)` | `tests/test_backup_etcd_snapshot.py` |
| `BAK-034` | `Deploy the etcd snapshot script (POSIX sh, run-before hook)` | `tests/test_backup_etcd_snapshot.py` |
| `BAK-035` | `Ensure the etcd snapshot directory exists (0700; also creates /var/backups on hosts that lack it)` | `tests/test_backup_etcd_snapshot.py` |
| `BAK-036` | `Fail before the backup files are written when a command the OpenBao snapshot needs is missing (read-only probe)` | `tests/test_backup_openbao_snapshot.py` |
| `BAK-037` | `Deploy the OpenBao snapshot script (POSIX sh, run-before hook)` | `tests/test_backup_openbao_snapshot.py` |
| `BAK-038` | `Ensure the OpenBao snapshot directory exists (0700; also creates /var/backups on hosts that lack it)` | `tests/test_backup_openbao_snapshot.py` |
| `BAK-040` | `Deploy backup systemd service` | `tests/test_backup.py`, `tests/test_backup_role.py` |
| `BAK-041` | `Deploy backup systemd timer (Persistent=true)` | `tests/test_backup.py`, `tests/test_backup_role.py` |
| `BAK-042` | `Apply pending systemd reload before enabling the timer` | `tests/test_backup_role.py` |
| `BAK-043` | `Enable and start the backup timer` | `tests/test_backup_role.py` |
| `BAK-044` | `Deploy backup cron.d schedule (Rocky 8 and non-systemd hosts)` | `tests/test_backup.py`, `tests/test_backup_role.py` |
| `BAK-045` | `Remove the cron.d schedule on systemd-timer hosts` | `tests/test_backup_role.py` |
| `BAK-050` | `Probe whether the restic repository exists (read-only, restic cat config)` | `tests/test_backup.py` |
| `BAK-051` | `Fail when the repository probe errors for a reason other than a missing repository` | `tests/test_backup.py` |
| `BAK-052` | `Initialize the restic repository when it does not exist` | `tests/test_backup.py` |
| `BAK-060` | `Assert the controller OpenObserve ingestion token exists` | `tests/test_backup.py` |
| `BAK-061` | `Emit the job=inventory event to backup_logs` | `tests/test_backup.py` |
| `BAK-062` | `Read the controller OpenObserve ingestion credential from OpenBao` | `tests/test_backup.py` |
| `BAK-201` | `Check which conditional standard backup paths exist (raw, read-only)` | `tests/test_backup_raw.py` |
| `BAK-202` | `Present the raw probe like the modern stat results` | `tests/test_backup_raw.py` |
| `BAK-203` | `Ensure restic and result directories exist (raw)` | `tests/test_backup_raw.py` |
| `BAK-204` | `Deploy restic credentials env file (raw, 0600, no_log, no diff)` | `tests/test_backup_raw.py` |
| `BAK-205` | `Deploy restic repository password file (raw, 0600, no_log, no diff)` | `tests/test_backup_raw.py` |
| `BAK-206` | `Deploy the backup result hook (raw, POSIX sh, one JSON line per run)` | `tests/test_backup_raw.py` |
| `BAK-207` | `Deploy logrotate configuration for backup.jsonl (raw)` | `tests/test_backup_raw.py` |
| `BAK-208` | `Deploy resticprofile profile (raw, validated with resticprofile show)` | `tests/test_backup_raw.py` |
| `BAK-209` | `Deliver pinned restic binary (raw)` | `tests/test_backup_raw.py` |
| `BAK-210` | `Deliver pinned resticprofile binary (raw)` | `tests/test_backup_raw.py` |
| `BAK-211` | `Switch restic install symlink to the delivered version (raw)` | `tests/test_backup_raw.py` |
| `BAK-212` | `Switch resticprofile install symlink to the delivered version (raw)` | `tests/test_backup_raw.py` |
| `BAK-213` | `Deploy backup cron.d schedule (raw)` | `tests/test_backup_raw.py` |
| `BAK-215` | `Probe whether the restic repository exists (raw, read-only, restic cat config)` | `tests/test_backup_raw.py` |
| `BAK-216` | `Fail when the repository probe errors for a reason other than a missing repository` | `tests/test_backup_raw.py` |
| `BAK-217` | `Initialize the restic repository when it does not exist (raw)` | `tests/test_backup_raw.py` |
| `BAK-218` | `Fail before the backup files are written when sqlite3 is missing on a host that uses backup_sqlite_snapshots (raw, read-only probe)` | `tests/test_backup_raw.py` |
| `BAK-219` | `Deploy the SQLite snapshot script (raw, POSIX sh, run-before hook)` | `tests/test_backup_raw.py` |
| `BAK-223` | `Fail when an etcd or OpenBao snapshot is set on a raw path host (not supported)` | `tests/test_backup_etcd_snapshot.py` |
| `BAK-220` | `Assert the host key policy allows deletes under locks/ only` | `tests/test_backup_host_key_policy.py` |
| `BAK-070` | `Load the shared Host Agents version table and constants from agent_binary` | `tests/test_backup_maintenance.py` |
| `BAK-071` | `Read the maintenance documents from OpenBao (backup_openbao_required)` | `tests/test_backup_maintenance.py` |
| `BAK-072` | `Resolve and assert the maintenance inputs (repo password, maintenance key, controller token)` | `tests/test_backup_maintenance.py` |
| `BAK-073` | `Detect the controller architecture for the pinned restic` | `tests/test_backup_maintenance.py` |
| `BAK-074` | `Resolve the controller restic paths from the pinned version table` | `tests/test_backup_maintenance.py` |
| `BAK-075` | `Download the pinned restic release on the controller and verify SHA256` | `tests/test_backup_maintenance.py` |
| `BAK-076` | `Decompress restic into the shared controller cache` | `tests/test_backup_maintenance.py` |
| `BAK-077` | `Derive repository and the monthly read-subset decision` | `tests/test_backup_maintenance.py` |
| `BAK-078` | `Run restic check` | `tests/test_backup_maintenance.py` |
| `BAK-079` | `Run restic check --read-data-subset (first Sunday of the month)` | `tests/test_backup_maintenance.py` |
| `BAK-080` | `Run restic forget --prune only when every check succeeded` | `tests/test_backup_maintenance.py` |
| `BAK-081` | `Build the job=maintenance events (host x command)` | `tests/test_backup_maintenance.py` |
| `BAK-082` | `Post the job=maintenance events to backup_logs` | `tests/test_backup_maintenance.py` |
| `BAK-083` | `Fail the host when any maintenance command failed` | `tests/test_backup_maintenance.py` |
| `BAK-084` | `Ensure the controller restic cache directory exists` | `tests/test_backup_maintenance.py` |
| `BAK-085` | `Derive the restic environment from the repository` | `tests/test_backup_maintenance.py` |
| `BAK-086` | `Assert the controller architecture is supported` | `tests/test_backup_maintenance.py` |
| `BAK-087` | `Log in to OpenBao once through the shared read point (token for the whole play)` | `tests/test_backup_maintenance.py` |
| `BAK-088` | `Validate the maintenance mode and read-subset option before any command` | `tests/test_backup_maintenance.py` |
| `BAK-089` | `Preview retention with restic forget --dry-run only when every check succeeded` | `tests/test_backup_maintenance.py` |
| `BAK-090` | `Report the retention preview counts (keep/remove)` | `tests/test_backup_maintenance.py` |

> 예약 번호: `BAK-214`(IA에서 비어 있던 번호)·`BAK-221`·`BAK-222`는 의도적으로 건너뛴 번호이며 태스크가 없다(재사용하지 않는다).

## 백업 저장소 점검·정리 (Repo Maintenance, BAK-070~BAK-090)

컨트롤러에서만 돌고 대상 호스트에는 접속하지 않는다(`connection: local`). 대상은 `target_hosts` ∩ 호스트별 `host_agents.enabled`
(env > OpenBao Asset 문서 > 인벤토리, `HAG-005~006`)다. `target_hosts`를 비우면 `all`(enabled=true 호스트 전체)이다.
`all`은 OpenBao의 Asset 목록에서 찾으므로 인벤토리에 호스트가 없어도 된다(AppRole에 `host-agents-roster` 정책 필요, `HAG-008`).
호스트별 순서는 `restic check` → (매월 첫째 일요일 `Asia/Seoul` 달력 또는 `always`) `restic check --read-data-subset=10%` →
모든 점검이 성공한 호스트만 `backup_maintenance_mode`에 따라 정리·미리 보기를 한다. `forget`/`prune`은 강제 `unlock` 없이
`--retry-lock=30m`으로 다른 작업의 잠금을 기다린다.

| 실행 방식 (`backup_maintenance_mode`) | 동작 | 저장소 변경 |
|---|---|---|
| `full` (기본) | 점검 성공 후 `restic forget --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune` | 있음 |
| `check` | 점검만. `check` 이벤트만 전송 | 없음 |
| `preview` | 점검 성공 후 `restic forget ... --dry-run --json`으로 지울·남길 스냅샷 개수만 출력. `forget` 이벤트 없음 | 없음 |

`backup_maintenance_read_subset`은 `auto`(기본, 첫째 일요일) · `always` · `never`다. 잘못된 실행 방식·읽기 검사 값은
아무 저장소 명령 전에 실패한다(`BAK-088`). 예약은 **매일 05:00 KST**(UTC 기본값이면 `0 20 * * *`)이고 호스트 백업 창
02:00~03:59 KST와 겹치지 않는다.

**OpenBao 입력**(`roles/backup/vars/main.yml`의 `backup_openbao_required`): `inventory/assets/<host>`(description·`agents.backup.bucket` 선택),
`secrets/assets/<host>/agents`(`restic_password`), `secrets/services/rustfs/maintenance`(`access_key`·`secret_key`),
`secrets/services/openobserve/ingest`(`username`·`password`), `inventory/services/rustfs`(`url`·`region`·`ca_file` 선택),
`inventory/services/openobserve`(`url`·`org`). 필수 키가 빠진 호스트는 명령 전에 그 호스트만 실패하고 메시지에는 키 이름만 있다.

### `job=maintenance` 이벤트 고정 표

이 표가 이벤트 생성·알림 계약의 출처다. 호스트×실행 명령 하나당 이벤트 하나를 `backup_logs`로 한 번에 전송한다.

| 필드 | 값의 뜻 | 건너뛴 명령·미리 보기 규칙 |
|---|---|---|
| `job` | 항상 `maintenance` | 실행된 명령에만 이벤트를 만든다 |
| `host` | `inventory_hostname` | 건너뛴 명령(첫째 일요일이 아닌 날의 읽기 검사, 점검 실패 뒤의 정리/미리 보기)에는 이벤트가 없다 |
| `command` | `check` 또는 `forget` | `preview`는 `command=forget` 이벤트를 보내지 않는다(출력·요약에만 남긴다) |
| `success` | 명령 종료 코드가 0이면 `true` | 전송 실패도 호스트 실패다 |
| `duration` | 명령 실행 시간(초, 정수) | 건너뛴 명령은 시간을 만들지 않는다 |
| `error` | 실패 시 오류 요약(제어문자·개행 정리, 500자 이하). 성공 시 빈 문자열 | 비밀 값은 넣지 않는다 |

전송은 `BAK-082`가 호스트당 한 번 하고, 판정(`BAK-083`)은 전송 뒤에 한다. 한 호스트라도 점검·정리·미리 보기·전송이
실패하면 Semaphore 실행은 실패로 끝나지만 다른 호스트는 끝까지 처리된다.

## CentOS 6/7 raw 경로

AnsiballZ 모듈을 쓸 수 없어 모든 원격 작업이 raw다. 같은 템플릿을 컨트롤러에서 렌더링해(`lookup('template')`) 공용 롤 `raw_provisioning`(`upload`)으로 올리고, 바이너리는 `agent_binary`(`raw_deliver`·`raw_switch`)로 전달·전환한다. 결과 설정·일정은 현대 경로 골든(`tests/golden/backup/`)과 바이트까지 같다(`BAK-208` 등). 버전 행은 CentOS 6이 `legacy_el6`(restic 0.17.3, resticprofile 0.29.1), CentOS 7이 `default`다. `--check`는 대상을 바꾸지 않고(비밀 파일은 내용 없이 알림만), 두 번째 실행은 변경 0건이다. 태그 분리는 현대 경로와 같다(설치·스케줄·repo init `agents_install`, 설정 `agents_config`).

## 백업 관측성 및 알림 계약

호스트는 `resticprofile`의 `run-finally` 훅(`/usr/local/sbin/host-agents-backup-event`)으로 `/var/log/host-agents/backup.jsonl`에 실행마다 한 줄 JSON을 추가하고(`status-file`은
`/var/lib/host-agents/restic-status.json`), `monitoring`의 otelcol이 읽어 OpenObserve `backup_logs` 스트림(보존 1년)으로 보낸다. 서버 측 알림은 아래 **고정 필드명**만 사용한다.

| 이벤트 | 발생원 | 필드 |
|---|---|---|
| `job=backup` | 호스트 훅 | `job`, `host`, `command`(`backup`), `success`(bool), `exit_code`, `duration`(초), `error`(실패 시 마지막 오류 요약, 500자 이하), `ts`(UTC ISO8601) |
| `job=maintenance` | 중앙 Repo Maintenance(`playbooks/host_agents_maintenance.yml`, `BAK-081`) | `job`, `host`, `command`, `success`, `duration`, `error` |
| `job=inventory` | 설치 끝에 컨트롤러(`BAK-061`, Config 제외) | `job`, `host`, `deployed_at`(UTC ISO8601) |

| 알림 | 조건 |
|---|---|
| 백업 실패 | `job=backup` 이고 `success=false` — 즉시 |
| 백업 누락 | 호스트별 마지막 `job=backup`·`success=true`가 **26h** 초과 |
| 무결성 검사 실패 | `job=maintenance`, `command=check`, `success=false` |
| 유지보수 누락 | 호스트별 마지막 `command=check`가 **8일** 초과 |
| 수집 중단 | 호스트 `hostmetrics` 메트릭 부재 **15분** |
| 미실행 호스트 | `job=inventory` 등록 후 `job=backup` 이벤트가 없음 |
