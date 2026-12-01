# 로그는 엣지에서 Envelope Parsing만 하고, 의미 해석은 중앙에서 한다

상태: 채택 (출처: infra-automation ADR-0008 결정 요지)

## 결정

- 수집기(otelcol operator)는 로그 줄의 **고정 포맷이 정한 필드**(시각, 프로세스, pid, 포맷이 가진 경우의 severity)만 `attributes`·`Timestamp`·`severity`로 올린다.
  원문 `body`는 바이트 단위로 바꾸지 않는다(원문이 ISMS 2.9.4 증거다).
- 메시지가 무슨 뜻인지(sshd 사용자·IP, sudo 명령, OCSF 정규화) 해석은 OpenObserve ingest 함수에서 중앙이 한다. 이 저장소의 범위가 아니다.
- 필드 이름은 OTel semantic conventions를 따른다.
- severity는 포맷이 실제로 갖고 있을 때만 채운다(journald `PRIORITY`, fail2ban·dnf 레벨). 키워드로 추정하지 않는다.
- 이벤트 시각은 `Timestamp`, 수집 시각은 `ObservedTimestamp`. RFC3164 줄은 호스트의 실제 타임존으로 해석하고 읽지 못하면 `timezone` 변수로 대체하며 WARN한다.
- 파싱에 실패한 줄도 버리지 않고 원문 그대로 `log.parse_error=true`로 보낸다. 성공한 줄에는 `false`를 명시한다(컬럼이 없으면 실패율 알림 SQL이 깨진다).
- `app_logs`는 포맷을 모르므로 파싱하지 않는다. 컨테이너 로그(`filelog/containers`)만 포맷이 실제로 가진 **레벨만** 올리고 본문·`log.parse_error`는 건드리지 않는다.

## 검토한 대안(기각)

- 엣지 전부 파싱: 규칙 하나마다 전 호스트에 재배포하고 해석이 바이너리 두 버전에 묶인다.
- 중앙 전부 파싱(UI 관리): 규칙이 Git 밖에 있어 필드 계약이 어긋나도 모른다.
- 검색 시 파싱: 알림 쿼리마다 정규식이 중복되고 무겁다.
- 본문을 파싱 결과로 교체: 원문 증거가 사라진다.

출처: infra-automation ADR-0008.
