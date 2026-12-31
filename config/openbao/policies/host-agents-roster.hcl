# 복구용 기록이다. OpenBao(namespace infra)에 자동 반영되지 않는다. 바꿀 때는 이 파일과 OpenBao를 같이 고친다.
# 적용: bao policy write host-agents-roster config/openbao/policies/host-agents-roster.hcl
#
# Host Agents(host_agents_v2, backup_maintenance) 대상 해석: Asset 이름 목록(list) 한 경로만 연다. Asset 문서 읽기는 asset-agents가 이미 준다.
# 목록에는 문서 이름만 보이고 값은 열리지 않는다. LIST 요청의 ACL 경로는 끝에 /가 붙어 정책 경로도 /로 끝난다.
# 이 권한이 없으면 대상 해석(host_agents_roster lookup)이 403으로 실패한다. 서버·작업 계열의 list 권한은 원래 periodic-check에만
# 있었고, 이 정책이 그 규칙의 예외다(Asset 목록이 있어야 OpenBao의 host_agents.enabled로 대상을 정한다. docs/adr/0007).
path "inventory/metadata/assets/" {
  capabilities = ["list"]
}
