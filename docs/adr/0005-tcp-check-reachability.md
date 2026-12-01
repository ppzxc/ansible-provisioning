# 서버 도달성은 중앙 otelcol `tcpcheck`로 보고 OpenObserve에서 알린다

상태: 채택 (출처: infra-automation ADR-0010 결정 요지)

## 결정

- 변수 `host_agents_o2_health_checker`가 가리키는 검사하는 쪽 호스트 하나의 otelcol에만 `tcpcheck` 수신기를 붙인다(기본은 어디에도 안 붙는다). 로스터 `servers` 전체(Host Agents Backup Only 포함, 제외 그룹 `tcpcheck_excluded` 제외)의
  SSH 포트를 60초마다 검사하고 결과를 OpenObserve 메트릭으로 보낸다. `tcpcheck.status = 0`이 5분 이어지면 Unreachable Host 알림이다(알림 정의는 이 저장소 범위 밖).
- 대상 목록은 OpenBao Endpoint(ssh)의 주소·포트에서 만든다. 새로 열 포트는 없다(검사 호스트의 출발지가 이미 SSH를 열어 두었다).
- `tcp_check`는 otelcol 0.161.0 행에만 있고 CentOS 6 행(0.119.0)에는 없다.
- 도달성만 본다. 포트가 열렸다고 OS가 건강하다는 뜻은 아니다.
- 검사 호스트가 죽으면 `tcpcheck` 메트릭 전체가 끊긴다. 검사 호스트 자신은 Silent Host 로스터로 잡는다. OpenObserve 자체의 중단은
  검사 호스트의 타이머(`openobserve-health-check`)가 헬스 엔드포인트를 5분마다 확인해 직접 통지한다.

## 검토한 대안(기각)

- Uptime Kuma: 공식 쓰기 API가 없어 코드로 관리하기 어렵고 출발지가 서버 SSH 방화벽에 열려 있지 않을 수 있다.
- LibreNMS ping: 서버 알림이 두 곳으로 갈라진다.
- Silent Host 알림이 겸함: Backup Only 호스트를 못 잡고 서버 다운과 수집기 중단을 구분하지 못한다.
- `icmpcheck`: development 단계이고 contrib에 없다.

## 열린 문제

`via`(경유) Endpoint는 지금 대상에서 구분하지 않고 ssh Endpoint의 주소·포트를 그대로 쓴다. Endpoint를 내부 주소와 경유지로 바꾸면
검사 호스트가 그 내부 주소에 닿지 못해 Unreachable Host 오탐이 난다. Service Address Pin 운영 절차의 Endpoint 전환 전에 별도로 정해야 한다(README 참고).

출처: infra-automation ADR-0010.
