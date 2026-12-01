# 롤 이름은 monitoring·backup이고 변수 이름은 infra-automation 것을 그대로 쓴다

상태: 채택

## 결정

- Host Agents 롤은 `monitoring`(수집)과 `backup`(백업)이다. 뼈대의 `otelcol`·`restic`은 폐기한다.
- AGENTS.md의 `provisioning_<롤>_*` 이름공간 규칙은 이 두 롤에서 **예외**다. 변수는 infra-automation의 이름
  (`otel_*`, `host_agents_*`, `monitoring_*`, `backup_*`, `target_hosts`)을 그대로 둔다.
- Host Agents 지원 롤 `agent_binary`·`service_address_pin`·`raw_provisioning`도 같은 예외다. 두 에이전트 롤이 공유하는
  값(`host_agents_*`)을 읽으므로 이름을 맞춘다.
- 새 용도(docker, 유저 등)는 계속 `provisioning_<롤>_*`를 쓴다.

## 이유

- Semaphore 템플릿의 변수와 infra-automation과의 설정만 재적용 대조(차이 0건)가 같은 변수 이름에 기대므로
  이름을 바꾸면 이전 비교가 깨진다.
- 롤 이름이 infra-automation과 같아야 명세 ID(`MON-*`, `BAK-*`)와 문서가 그대로 이어진다.

## 결과

- 예외는 Host Agents 롤(`monitoring`·`backup`과 위 지원 롤)에 한정한다. ansible-lint는 `var-naming[no-role-prefix]`를 건너뛴다(.ansible-lint).
