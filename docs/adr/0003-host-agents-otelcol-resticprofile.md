# Host Agents는 otelcol-contrib와 resticprofile을 컨트롤러가 고정 버전으로 배포한다

상태: 채택 (출처: infra-automation ADR-0006 결정 요지)

## 결정

- **진입점 하나**: `playbooks/host_agents.yml`. 접속 해석 → 적용(`monitoring` + `backup`, `serial: 25%`) → 임시 키 정리 세 단계다.
  해석·정리 플레이와 입력 해석은 `always` 태그라 `--tags` 실행에서도 돈다.
- **템플릿 세 개(이 저장소는 둘), 태그로 가른다**: 태그 없음(설치와 설정 전체), `agents_config`(두 에이전트 설정만, 설치·repo 초기화·등록 이벤트 없음,
  `--check --diff` 지원), `backup`(백업 에이전트만). 보조 태그 `agents_install`, `otel`, `raid`, `time_sync`.
- **대상**: `target_hosts` ∩ 호스트별 `enabled`(OpenBao Asset 문서 우선, 인벤토리 그룹 폴백. `docs/adr/0007-*`). `target_hosts`는 필수다. 부분 설치(옛 Backup Only 그룹)는 없앴다.
- **입력**: 호스트별 에이전트 비밀(수집 토큰, restic 비밀번호, RustFS 키)과 Service URL은 OpenBao(또는 로컬 인벤토리 변수)에서 읽는다.
  필수 키가 빠지거나 제외할 수 없는 경로를 제외하려 하면 호스트를 바꾸기 전에 실패한다(fail-closed). 시크릿은 `no_log`와 `diff: false`로 다루고,
  설정 파일은 `${env:...}`로 참조해 `--diff`가 시크릿 없이 변경만 보여 준다.
- **바이너리**: 컨트롤러가 받아 Git에 고정한 sha256으로 검증한 뒤 푸시한다(호스트는 인터넷을 쓰지 않는다). 새 설정을 새 바이너리로
  검증(`otelcol-contrib validate`, `resticprofile show`)한 뒤에만 symlink를 바꾸고, 직전 버전 1개를 남긴다. CentOS 6는 별도 버전 행(Go 1.23 마지막 빌드)이다.
- **수집(ISMS 2.9.4)**: 표준 로그 경로 합집합(없는 파일은 무시), 스트림 `security_logs`·`system_logs`·`app_logs`·`backup_logs`,
  `security_logs` 경로는 제외 불가, `start_at: end`와 `file_storage` 체크포인트. 로그 exporter는 디스크 영속 큐와 역압(원본 파일이 버퍼)으로 장애 시 무손실을 지향하고, 메트릭은 메모리 큐다.
- **백업(ISMS 2.9.3)**: 호스트별 버킷 루트의 restic repo, 필수 경로 제외 불가, 매일 02:00~03:59 중 호스트별 고정 시각, 보관 daily 7/weekly 4/monthly 12.
  스케줄은 resticprofile 내장 `schedule` 대신 Ansible이 systemd timer 또는 cron.d를 직접 템플릿한다(check/diff 가능, CentOS 7·Rocky 8 호환).
  repo 초기화는 설치 때만 한다. 결과는 `backup.jsonl` → `backup_logs`로 관제한다.
- **`--check --diff`**: 설정 경로는 호스트를 바꾸지 않고 변경 미리 보기를 낸다.

## 이 저장소에서

- 롤은 `monitoring`, `backup`이고 공용 배포·전환·버전 표는 `agent_binary` 롤이다(두 롤이 같은 표를 읽는다, `BAK-001`).
- 호스트 변경 내역 요약은 `docs/host-agents-deploy-inventory.md`, 태스크 명세는 `docs/spec/monitoring.md`·`backup.md`.
- 저장소 정리(`forget --prune`, `check`)는 범위 밖이다(후속).
- 출처: infra-automation ADR-0006(§2.1 실행 구조, §2.3 수집, §2.4~2.5 백업, §2.8 버전 고정, §2.9 CentOS 6/7).
