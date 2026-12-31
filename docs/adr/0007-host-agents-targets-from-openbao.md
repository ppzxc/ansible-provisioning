# Host Agents 대상은 OpenBao Asset 문서가 정한다

상태: 채택 (출처: Spec #23)

## 맥락

Host Agents의 설정은 모두 OpenBao에서 읽는데 대상(어느 호스트에 적용하나)만 인벤토리 그룹(`servers`, `host_agents_excluded`, `tcpcheck_excluded`)에 있었다.
호스트를 편입·제외할 때 OpenBao와 인벤토리를 둘 다 고쳐야 했다. 수집과 백업 중 하나만 설치하는 부분 설치(`host_agents_backup_only`)는 쓰는 곳이 없었다.

## 결정

- 호스트의 Asset 문서(`inventory/assets/<이름>`)에 `host_agents` 객체를 둔다: `enabled`(필수 bool)와 `tcpcheck`(선택 bool, 기본 true).
  `enabled: true`면 수집과 백업을 모두 설치·설정하고, `false`거나 객체가 없으면 Host Agents 전체를 건너뛴다. 부분 설치는 없다.
- 우선순위는 호스트별·필드별로 env(Extra variable `host_agents_roster`, `host_agents_tcpcheck_excluded`) > OpenBao 문서 > 인벤토리 그룹이다.
  문서에 객체가 없는 호스트는 전환 기간 동안 인벤토리 그룹이 정한다. 시딩이 끝나면 인벤토리에서 그룹을 걷어낸다.
- **모든 변수는 같은 순서로 해석한다**: 호스트별·필드별로 env(Extra variable) > OpenBao > 인벤토리이고, 마지막이 기본값이다. 새 호스트별 설정은 이 순서를 따른다.
  이 순서를 따르는 설정은 `enabled`·`tcpcheck`, 검사하는 호스트(`host_agents.o2_health_checker`, 인벤토리 층은 `all` 변수 `host_agents_o2_health_checker`),
  SSH 구식 알고리즘(ssh Endpoint의 `legacy_algorithms`, env는 Extra variable `ssh_legacy_algorithms_override`, 인벤토리 층은 호스트 변수 `ssh_legacy_algorithms`)이다.
  검사하는 호스트는 해석 결과가 한 대여야 하고, 2대 이상이면 실패한다.
- 진입점 Play 0이 대상을 해석해 `add_host`로 그룹 `host_agents_targets`에 모은다. 인벤토리에 없는 호스트도 대상이 된다. 대상이 0대면 실패한다.
- 해석은 OpenBao의 `inventory/metadata/assets/` 목록과 각 Asset 문서(시크릿 아님)를 읽는다. AppRole에 목록 권한이 필요하다.

## 결과

- 편입·제외는 Asset 문서 하나를 고치는 일이다. 인벤토리는 전환 기간의 폴백이다.
- KV v2는 문서 전체를 바꿔 쓰므로 `host_agents`를 시딩할 때는 읽고 더해 쓴다.
- 해석기(`ppzxc.provisioning.host_agents_roster`)는 플레이북과 독립이라 다른 용도(백업 점검 등)가 같은 대상 규칙을 쓸 수 있다.
- 대상 해석은 `host_agents_v2`(배포)와 `backup_maintenance`(저장소 점검·정리) AppRole이 `inventory/metadata/assets/`를 list할 수 있어야 한다. 이 권한이 없으면 목록 읽기가 403으로 실패한다. 정책과 역할 연결은 `config/openbao/`에 복구용으로 기록한다. 자동으로 반영되지 않으므로 바꿀 때는 파일과 OpenBao를 같이 고친다.
