#!/bin/sh
# Ansible managed — 백업 직전 OpenBao raft 스냅샷 (#45).
#
#   host-agents-openbao-snapshot <dest_dir> <url>
#
# resticprofile의 run-before 훅이 호출한다. 실행 중인 raft 파일을 그대로 복사하면 복원하지 못할 수 있으므로 API로 스냅샷을 받고,
# 안에 든 체크섬이 맞는 파일만 <dest_dir>에 남긴다. 실패하면 0이 아닌 코드로 끝나 백업 결과가 실패로 남는다.
# 로그인 값은 환경 변수(BAO_SNAPSHOT_ROLE_ID, BAO_SNAPSHOT_SECRET_ID)로 받고, 프로세스 목록에 보이지 않게 curl에는 표준 입력으로 넘긴다.
export LC_ALL=C

if [ "$#" -ne 2 ]; then
    echo "usage: host-agents-openbao-snapshot <dest_dir> <url>" >&2
    exit 2
fi
dest=$1
url=$2
tmp="$dest/.openbao.tmp"

umask 077
mkdir -p "$dest" || exit 1
chmod 0700 "$dest" 2>/dev/null
rm -f "$dest/openbao.snap" "$tmp"

fail() {
    echo "openbao snapshot: $1" >&2
    rm -f "$tmp"
    exit 1
}

if [ -z "$BAO_SNAPSHOT_ROLE_ID" ] || [ -z "$BAO_SNAPSHOT_SECRET_ID" ]; then
    fail "BAO_SNAPSHOT_ROLE_ID or BAO_SNAPSHOT_SECRET_ID is not set"
fi

token=$(printf '{"role_id":"%s","secret_id":"%s"}' "$BAO_SNAPSHOT_ROLE_ID" "$BAO_SNAPSHOT_SECRET_ID" |
    curl -sS -f -m 30 --data-binary @- "$url/v1/auth/approle/login" |
    sed -n 's/.*"client_token":"\([^"]*\)".*/\1/p')
[ -n "$token" ] || fail "login failed: $url"

printf 'header = "X-Vault-Token: %s"\n' "$token" |
    curl -sS -f -m 600 -K - -o "$tmp" "$url/v1/sys/storage/raft/snapshot" || fail "download failed: $url"

want=$(tar -xzOf "$tmp" SHA256SUMS 2>/dev/null | sed -n 's/^\([0-9a-f]\{64\}\) .*state\.bin$/\1/p')
got=$(tar -xzOf "$tmp" state.bin 2>/dev/null | sha256sum | cut -d' ' -f1)
if [ -z "$want" ] || [ "$want" != "$got" ]; then
    fail "snapshot checksum does not match"
fi

mv -f "$tmp" "$dest/openbao.snap" || fail "cannot move the snapshot into place"
