# 테스트 이미지: systemd가 도는 Rocky 9(geerlingguy). sshd와 호스트 키만 미리 굽고 나머지는 시나리오가 한다.
FROM geerlingguy/docker-rockylinux9-ansible:latest
ARG DOCKERFILE_SHA=unknown
# 운영 호스트에는 crond가 있다. 롤은 RAID·시각 동기 수집기(MON-233/MON-253)와 백업(BAK-044)을 /etc/cron.d로 배포하므로 테스트 이미지에도 cronie(=/etc/cron.d)를 둔다.
LABEL infra.dockerfile.sha=$DOCKERFILE_SHA
RUN dnf install -y openssh-server cronie && ssh-keygen -A && dnf clean all \
    && echo 'keepcache=1' >> /etc/dnf/dnf.conf
# GitHub Actions 러너(커널 6.17)에서 /etc/shadow가 기본 0000이면 setuid sudo의 PAM 계정 검사가 shadow를 읽지 못해
# "PAM account management error"로 모든 become이 실패한다(0600이면 통과, 로컬 Docker Desktop에서는 재현되지 않는다). 테스트 이미지에서만 0600으로 둔다.
RUN chmod 0600 /etc/shadow
