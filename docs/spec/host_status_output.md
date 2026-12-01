# 호스트 상태 수집기 출력 필드 (고정 표)

RAID 상태 수집기(`host-agents-raid-status.sh`)와 시각 동기 수집기(`host-agents-time-sync.sh`)가 한 줄에 하나씩 쓰는 JSON의 필드 이름과 뜻이다.
이 표가 **출처**다. 스크립트 출력이 이 표와 다르면 `tests/test_host_status_output_table.py`가 실패한다(`MON-270`, `MON-271`).

**출처 계약**: infra-automation의 OpenObserve Config(알림 조건·필드 매핑)는 예전에 두 스크립트를 직접 읽어 필드를 맞췄다. 스크립트가 이 저장소로 옮겨졌으므로
OpenObserve Config는 스크립트 대신 이 표를 출처로 읽는다(infra-automation 쪽 변경은 별도 이슈). 필드를 더하거나 빼거나 뜻을 바꾸면 이 표를 먼저 고친다.

표의 `kind` 칸이 `전체`면 그 수집기의 모든 줄에 있는 필드다. 그 밖에는 해당 `kind`에만 있다. 값이 없으면 `null` 또는 빈 문자열로 항상 내보낸다.

## RAID 상태 (`raid.jsonl`)

종류(`kind`): `controller`, `logical_drive`, `physical_drive`, `cache_battery`, `tool_status`(실행마다 정확히 1줄).

| 필드 | kind | 뜻 |
|---|---|---|
| `ts` | 전체 | 수집 시각(UTC, ISO 8601). 한 실행의 모든 줄이 같다 |
| `schema` | 전체 | 줄 형식 버전(정수, 지금 1) |
| `run_id` | 전체 | 실행 식별자. 한 실행의 모든 줄이 같다 |
| `kind` | 전체 | 레코드 종류 |
| `family` | 전체 | 도구 계열: `smartarray`(HPE Smart Array) 또는 `megaraid`(Broadcom/HPE MegaRAID) |
| `tool` | 전체 | 읽은 도구 이름(`ssacli`, `storcli64` 등). 도구가 없으면 `none` |
| `hw_type` | controller, logical_drive, physical_drive, cache_battery | 하드웨어 종류 |
| `hw_id` | controller, logical_drive, physical_drive, cache_battery | 하드웨어 식별자(컨트롤러 id가 앞에 붙는다) |
| `hw_parent` | controller, logical_drive, physical_drive, cache_battery | 상위 하드웨어의 `hw_id` |
| `hw_name` | controller, logical_drive, physical_drive, cache_battery | 사람이 읽는 이름 |
| `hw_state` | controller, logical_drive, physical_drive, cache_battery | 정규화 상태(`ok`, `degraded`, `failed` 등) |
| `raw_state` | controller, logical_drive, physical_drive, cache_battery | 도구가 보고한 원문 상태 |
| `operation` | controller, logical_drive, physical_drive, cache_battery | 진행 중 작업(`none`, 재구축 등) |
| `progress_pct` | controller, logical_drive, physical_drive, cache_battery | 진행 중 작업의 진행률(%). 없으면 `null` |
| `raw` | controller, logical_drive, physical_drive, cache_battery | 도구가 보고한 키-값을 담은 JSON 문자열 하나 |
| `hw_model` | controller, physical_drive | 모델명 |
| `hw_firmware_version` | controller, physical_drive | 펌웨어 버전 |
| `hw_driver_version` | controller | 드라이버 버전 |
| `temperature_c` | controller, physical_drive | 온도(섭씨) |
| `cache_temperature_c` | controller | 캐시 모듈 온도(섭씨) |
| `cache_present` | controller | 쓰기 캐시 모듈이 있는지(true/false) |
| `cache_size_gb` | controller | 캐시 크기(GB) |
| `cache_status` | controller | 캐시 상태(`ok`, `temporarily_disabled`, `permanently_disabled` 등) |
| `cache_reason` | controller | 캐시가 정상이 아닐 때의 원인 문장 |
| `backup_power` | controller, cache_battery | 캐시 백업 전원 종류(`battery`, `none` 등) |
| `backup_power_state` | controller | 백업 전원 상태 |
| `backup_power_operation` | controller | 백업 전원의 진행 중 작업(충전 등) |
| `write_cache_without_battery` | controller | 백업 전원 없이 쓰기 캐시를 켰는지(true/false) |
| `present` | cache_battery | 백업 전원이 있는지(true/false) |
| `count` | cache_battery | 백업 전원 개수 |
| `array` | logical_drive, physical_drive | 소속 어레이 |
| `raid_level` | logical_drive | RAID 레벨(예 `RAID10`) |
| `size` | logical_drive, physical_drive | 용량(도구 표기 그대로) |
| `os_device` | logical_drive | OS 장치 이름 |
| `write_cache_configured` | logical_drive | 설정한 쓰기 캐시 방식(`wb` 또는 `wt`) |
| `write_cache_effective` | logical_drive | 실제 적용 중인 쓰기 캐시 방식(`wb` 또는 `wt`) |
| `unrecoverable_media_errors` | logical_drive | 복구 불가 미디어 오류 수(도구 표기 그대로) |
| `slot` | physical_drive | 슬롯 위치(예 `1I:1:1`) |
| `interface` | physical_drive | 인터페이스(SAS, SATA 등) |
| `media` | physical_drive | 매체(HDD, SSD 등) |
| `drive_role` | physical_drive | 역할(`data`, `spare`, `unassigned`) |
| `hot_spare` | physical_drive | 핫스페어인지(true/false) |
| `predictive_failure` | physical_drive | 고장 예측 상태인지(true/false) |
| `max_temperature_c` | physical_drive | 최고 온도(섭씨) |
| `last_failure_reason` | physical_drive | 마지막 고장 사유 |
| `tool_version` | tool_status | 도구 버전 |
| `status` | tool_status | 실행 결과(`ok`, `no_tool`, `no_controller`, `error`, `timeout`, `locked`) |
| `exit_code` | tool_status | 도구 종료 코드 |
| `duration_s` | tool_status | 실행 시간(초) |
| `message` | tool_status | 실패·특이 사유(없으면 빈 문자열) |

## 시각 동기 (`time-sync.jsonl`)

한 실행에 `kind=time_sync` 한 줄이다. 모든 필드는 항상 있다.

| 필드 | kind | 뜻 |
|---|---|---|
| `ts` | time_sync | 수집 시각(UTC, ISO 8601) |
| `schema` | time_sync | 줄 형식 버전(정수, 지금 1) |
| `run_id` | time_sync | 실행 식별자 |
| `kind` | time_sync | 항상 `time_sync` |
| `family` | time_sync | 항상 `timesync` |
| `tool` | time_sync | 답한 도구(`chronyc`, `ntpq`, `timedatectl`, `rdate`). 없으면 `none` |
| `sync_status` | time_sync | `synced`, `unsynced`, `no_tool`, `error` 중 하나 |
| `synced` | time_sync | 동기 여부(true/false). `no_tool`·`error`면 `null` |
| `offset_ms` | time_sync | 시스템 시각 − 기준 시각(밀리초, 부호 있음). 알 수 없거나 동기 안 됐으면 `null` |
| `stratum` | time_sync | NTP stratum(정수). 모르면 `null` |
| `message` | time_sync | 이유 설명(없으면 빈 문자열) |
