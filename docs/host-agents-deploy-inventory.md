# Host Agents 배포 내역서

Semaphore 템플릿 **[에이전트] 수집·백업 에이전트 설치와 설정 (전체)**(`playbooks/host_agents.yml`, 태그 없음)가 호스트에 설치하는 항목의 요약이다.
값은 롤 기본값 기준이고, 호스트별 OpenBao 문서(`agents` 절)로 더하거나 뺀 항목은 반영하지 않았다. 태스크 단위 명세는 `docs/spec/monitoring.md`·`docs/spec/backup.md`,
결정 요지는 `docs/adr/0003-*`·`0004-*`다. 이 문서의 고정 값(버전 표)과 명세가 다르면 명세와 롤 코드가 맞다.

## 1. 실행

| 항목 | 내용 |
|---|---|
| 대상 | `target_hosts` ∩ 호스트별 `enabled`(env > OpenBao Asset 문서 `host_agents.enabled` > 인벤토리), 한 번에 25%. 모두 설치 또는 아예 설치 안 함 |
| 순서 | 접속 해석 → (OS 판별·입력 검증) → Service Address Pin → `monitoring`(otelcol) → `backup`(restic·resticprofile) → 임시 키 정리 |
| 경로 | `modern`(Ansible 모듈, systemd), `legacy_el7`(raw, systemd), `legacy_el6`(raw, SysV init) |
| 백업 스케줄 | modern은 systemd timer(Rocky 8은 cron.d), legacy는 cron.d |

## 2. 구성요소와 버전 표

버전·sha256은 Git에 고정하고 호스트별 오버라이드는 없다(`agent_binary` 롤의 표 하나를 `monitoring`·`backup`이 같이 읽는다, `BAK-001`).
이 표의 숫자(sha256 포함)는 `collections/ansible_collections/ppzxc/provisioning/roles/agent_binary/`가 원본이다.

| 구성요소 | 기본 행 (modern, legacy_el7) | legacy_el6 행 | 역할 |
|---|---|---|---|
| otelcol-contrib | 0.161.0 | 0.119.0 | 로그·메트릭 수집 → OpenObserve, 상주 서비스 |
| restic | 0.19.1 | 0.17.3 | 백업 엔진 → RustFS(S3), 매일 1회 |
| resticprofile | 0.33.1 | 0.29.1 | restic 프로파일 래퍼 |

- 컨트롤러가 받아 고정 sha256으로 검증한 뒤 푸시한다. 호스트는 인터넷을 쓰지 않는다. 지원 아키텍처는 amd64, arm64다.
- 설치 위치는 `/opt/host-agents/<agent>/<version>/`이고 `/usr/local/bin/`에 symlink를 둔다. 새 설정 검증을 통과한 뒤에만 symlink를 바꾸고 직전 버전 1개를 남긴다.
- CentOS 6 행은 커널 2.6.32에서 도는 마지막 Go 1.23 빌드다(만료 2027-12-31, 지나면 경고만). 이 행에는 `tcp_check`가 없다.
- 레거시 `node_exporter`는 제거한다.

## 3. 호스트에 생기는 것

| 경로 | 권한 | 내용 |
|---|---|---|
| `/etc/otelcol/config.yaml` | 0640 | 수집 설정(시크릿 없음, 배포 전 `validate`) |
| `/etc/otelcol-contrib/secrets.env` | 0600 | OpenObserve 인증(`O2_BASIC_AUTH`) |
| `/var/lib/otelcol/storage/` | 0750 | 로그 읽기 위치·전송 큐 |
| `otelcol-contrib.service` 또는 `/etc/init.d/otelcol-contrib` | 0644 / 0755 | modern·el7 / el6 |
| `/etc/restic/profiles.yaml` | 0600 | 백업 대상·제외·훅(시크릿 없음, 배포 전 `resticprofile show`) |
| `/etc/restic/env`, `/etc/restic/password` | 0600 | 호스트 전용 RustFS 키, repo 비밀번호 |
| `/var/log/host-agents/backup.jsonl` | 0640 | 백업 결과(실행당 1줄) |
| `host-agents-backup.timer` 또는 `/etc/cron.d/host-agents-backup` | 0644 | 백업 스케줄 |
| `/etc/hosts`의 마커 블록 | 0644 | Service Address Pin을 선언한 호스트만(`docs/spec/service_address_pin.md`) |
| RAID 상태·시간 동기 수집기, OpenObserve 상태 타이머 | | 해당 호스트에만(`docs/spec/monitoring.md`) |

modern 경로의 `otelcol` 계정은 `CAP_DAC_READ_SEARCH`만 갖고 `NoNewPrivileges`·`ProtectSystem=full`·`ProtectHome`·`PrivateTmp`로 하드닝한다. el7은 root다.

## 4. 기본 수집

| 스트림 | 경로(없는 파일은 무시) |
|---|---|
| `security_logs`(제외 불가) | `/var/log/secure`, `auth.log`, `audit/audit.log`, `sudo.log`, `fail2ban.log`, `firewalld` |
| `system_logs` | `messages`, `syslog`, `cron*`, `kern.log`, `boot.log`, `dnf.log`, `yum.log`, `dpkg.log`, journald(rsyslog가 없는 호스트만) |
| `backup_logs` | `/var/log/host-agents/backup.jsonl` |
| `app_logs` | 기본 없음. 추가 경로와 컨테이너 로그(`otel_container_logs`) |

- 배포 이후 새로 쓰인 줄부터 수집하고 원문은 바꾸지 않는다(Envelope Parsing, `docs/adr/0004-*`). 메트릭은 60초마다 cpu, memory, disk, filesystem, load, network, paging, processes다.
  `docker_stats`(`otel_docker_metrics`), OTLP HTTP 수신기(`otel_app_telemetry`, `docs/adr/0006-*`)는 켠 호스트만이다.
- 모든 로그·메트릭에 `host.name`(인벤토리 호스트 이름), `host.id`, `host.ip`, `os.*`, `deployment.environment.name`이 붙는다.
  `host_agents_environment`는 `production`·`staging`·`development`·`test` 중 하나여야 한다.
- 전송은 OpenObserve OTLP HTTP다. 로그는 스트림별 디스크 영속 큐와 역압, 메트릭·트레이스는 메모리 큐다.

## 5. 기본 백업

| 구분 | 경로 |
|---|---|
| 필수(제외 불가, ISMS 2.9.3) | `/etc`, `/var/spool/cron`, `/usr/local/bin`, `/usr/local/etc`, `/usr/local/sbin` |
| 있으면 포함 | `/opt/services` |
| 호스트별 추가 | Asset 문서 `agents.backup.extra_paths`(절대 경로, `/data/*/config` 같은 glob 가능) |
| 제외 | `/home/*/.cache`, `**/node_modules`, `*.tmp`, `*.swp`, `/etc/restic/password`, `CACHEDIR.TAG` 디렉터리 |

- repo는 호스트별 RustFS 버킷 루트(`backup-prod-<호스트 이름>`)이고 첫 설치 때만 초기화한다.
- 스케줄은 매일 02:00~03:59 중 호스트 이름으로 고정한 분이다. 보관은 daily 7 / weekly 4 / monthly 12이고, 저장소 정리는 이 저장소의 범위가 아니다.
- 결과 이벤트 한 줄(`job`, `host`, `command`, `success`, `exit_code`, `duration`, `error`, `ts`)이 `backup.jsonl`에 쌓여 `backup_logs`로 간다.

## 6. 설치 전용 작업

설정만 재적용(`--tags agents_config`)은 하지 않는다: repo 초기화(없을 때만, 다른 오류면 실패), 등록 이벤트(`job=inventory`, 모든 단계가 성공한 뒤 한 번), 바이너리 설치.

## 7. 입력 키(요약)

| 구분 | 키 | 필수 |
|---|---|---|
| 호스트별 비밀 | 수집 토큰, RustFS 키 한 쌍, restic 비밀번호 | 예 |
| 호스트별 설정 | 추가·제외 로그 경로, 도커 메트릭, 앱 텔레메트리, 컨테이너 로그, 추가·제외 백업 경로, 사전 훅, SQLite·etcd·OpenBao 스냅샷 | 아니오 |
| Service | OpenObserve URL·org, RustFS URL·region | URL 필수 |

필수 키가 없거나 제외할 수 없는 경로를 제외하려 하면 호스트를 바꾸기 전에 실패한다(fail-closed). 키 이름과 검증은 `docs/spec/openbao.md`·`docs/spec/monitoring.md`가 원본이다.
