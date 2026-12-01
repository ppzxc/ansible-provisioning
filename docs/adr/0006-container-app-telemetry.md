# 컨테이너 앱 텔레메트리는 호스트 otelcol의 OTLP HTTP 수신기로 받는다

상태: 채택 (출처: infra-automation ADR-0012 결정 요지)

## 결정

- 스위치 `otel_app_telemetry`가 켜진 호스트만(기본 꺼짐) OTLP **HTTP** 수신기를 연다. gRPC는 열지 않는다. 포트는 `otel_otlp_http_port`이고 모든 주소에 바인드한다.
  컨테이너는 `extra_hosts: host.docker.internal:host-gateway`로 호스트를 찾는다. 외부 노출은 방화벽이 막는다. <!-- infra-check: allow -->
- **traces**: OTLP → `memory_limiter` → `resource/host` → `batch` → 트레이스 전용 `otlphttp`(헤더 `stream-name: app_traces`). **metrics**: 같은 처리 → `otlphttp/metrics`.
- **logs는 OTLP로 받지 않는다.** 앱 로그는 컨테이너 로그(`filelog/containers`, 스위치 `otel_container_logs`)로만 받아 중복을 막는다.
- `resource/host`가 호스트 Resource Attribute를 덮어쓴다(앱이 보내는 호스트명은 컨테이너 hostname). `service.name`은 보낸 쪽 값을 둔다.
- 트레이스·앱 메트릭은 메모리 큐다. 로그만 디스크 영속 큐다(오래된 span은 어차피 버려지고 트레이스는 진단용이다).

## 검토한 대안(기각)

- 루프백 바인드: bridge 네트워크 컨테이너에 닿지 않는다.
- docker0 주소에만 바인드: docker 장애가 otelcol 전체와 로그 수집 장애로 번진다.
- 수집용 컨테이너: 관리할 구성 요소가 늘어난다.
- 트레이스 영속 큐: 로그 큐와 디스크를 다투고 오래된 트레이스는 버려진다.

## 결과

- otelcol 재시작이나 수집처 장기 장애 동안 트레이스·앱 메트릭은 잃는다.
- 잡음 규칙(어떤 span·시계열을 버릴지)은 이 결정의 범위가 아니다(`tests/test_noise_rules.py`와 명세 참고).

출처: infra-automation ADR-0012.
