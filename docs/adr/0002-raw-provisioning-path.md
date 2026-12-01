# CentOS 6/7는 `ansible.builtin.raw` 경로로 같은 결과를 낸다

상태: 채택 (출처: infra-automation ADR-0005 결정 요지)

## 결정

- Python 3.7+가 없는 CentOS 6/7는 ansible-core의 AnsiballZ 래퍼가 모든 표준 모듈에서 실패한다. 이런 호스트(`legacy_el6`, `legacy_el7`)는
  Ansible 모듈 대신 `ansible.builtin.raw`로 같은 결과를 낸다. 모듈 경로는 `modern`이다.
- `raw`는 항상 `changed`를 보고하므로 변경 여부는 규약으로 정한다. 내용 배포는 컨트롤러가 계산한 해시를 원격 `sha256sum`·`stat`(모드·소유자)과
  비교한다(`changed` = 해시 또는 모드 불일치). 파일이 없으면 빈 값이 나와 자연스럽게 `changed`다.
- `validate:`와 원자적 이동을 대신하는 헬퍼 하나를 쓴다: 대상과 같은 디렉터리의 `<dest>.raw.tmp`에 `umask 077`로 쓰고, 검증하고,
  검증이 통과한 뒤에만 `chown`/`chmod` 후 `mv`한다. 검증이 실패하면 임시 파일을 지우고 실패를 그대로 올린다. 내용은 base64로 보낸다.
- 큰 바이너리는 base64로 보내지 않는다. 컨트롤러가 `scp`로 스테이징 경로에 올리고, 원격 `sha256sum`이 고정 해시와 같을 때만 설치한다.
- CentOS 6(SysV init)과 7(systemd)은 서로 다른 두 raw 경로로 둔다. 템플릿은 같은 것을 쓰고 분기는 OS 사실만 본다.
- `--check`: 읽기 전용 프로브(`sha256sum`, `stat`, 비시크릿 `cat`)는 돌고, 변경 태스크는 건너뛰며, 렌더링본과 원격의 차이만 출력한다.
  시크릿 파일은 읽지도 출력하지도 않는다.

## 이 저장소에서

- 헬퍼·규약은 공용 롤 `raw_provisioning`과 `ppzxc.provisioning.raw_*` 필터에 한 번만 있다. `monitoring`·`backup`·`service_address_pin`이 같이 쓴다.
- 판별은 `playbooks/common/detect_raw_path.yml`이 한다. 판별 프로브는 `--check`에서도 돈다.

## 한계

- `restorecon -F`는 best-effort다. 모듈의 SELinux 재라벨링을 완전히 대신하지는 못한다.
- 출처: infra-automation ADR-0005(§2.1 sentinel, §2.2 헬퍼, §2.4·§5 check 모드).
