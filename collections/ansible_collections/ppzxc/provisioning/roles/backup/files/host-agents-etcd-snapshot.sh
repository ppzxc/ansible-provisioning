#!/bin/sh
# Ansible managed — 백업 직전 etcd 스냅샷 (#45).
#
#   host-agents-etcd-snapshot <dest_dir> <container> [<container> ...]
#
# resticprofile의 run-before 훅이 호출한다. 실행 중인 etcd의 데이터 파일을 그대로 복사하면 복원하지 못할 수 있으므로,
# etcdctl로 스냅샷을 만들고 etcdutl로 검증한 파일만 <dest_dir>에 남긴다. 하나라도 실패하면 0이 아닌 코드로 끝나 백업 결과가 실패로 남는다.
#
# etcd 이미지에는 셸이 없고 컨테이너 안에 쓴 파일은 지울 수 없다. 그래서 같은 이미지로 임시 컨테이너(--rm)를 띄워 호스트 디렉터리에 바로 쓴다.
# shortcut: 컨테이너 안의 http://127.0.0.1:2379에 인증 없이 붙는다. TLS나 인증을 켠 etcd가 생기면 접속 입력을 추가한다.
export LC_ALL=C

if [ "$#" -lt 2 ]; then
    echo "usage: host-agents-etcd-snapshot <dest_dir> <container> [<container> ...]" >&2
    exit 2
fi
dest=$1
shift

umask 077
mkdir -p "$dest" || exit 1
chmod 0700 "$dest" 2>/dev/null
# 지난 실행의 파일을 먼저 지운다: 입력에서 빠진 컨테이너의 옛 스냅샷이 계속 백업되지 않게 한다.
rm -f "$dest"/*.etcd-snapshot "$dest"/.*.tmp "$dest"/.*.tmp.part 2>/dev/null

fail() {
    echo "etcd snapshot: $1" >&2
    rm -f "$dest/$tmp" "$dest/$tmp.part"
    rc=1
}

# tool <network> <command> <args...>
tool() {
    net=$1
    cmd=$2
    shift 2
    docker run --rm --pull never --network "$net" --security-opt label=disable -v "$dest:/snapshot" --entrypoint "$cmd" "$image" "$@" >&2
}

rc=0
for container in "$@"; do
    tmp=".$container.tmp"
    if ! image=$(docker inspect --type container -f '{{.Image}}' "$container") || [ -z "$image" ]; then
        fail "container not found: $container"
        continue
    fi
    if ! tool "container:$container" etcdctl snapshot save "/snapshot/$tmp"; then
        fail "snapshot save failed: $container"
        continue
    fi
    if [ ! -s "$dest/$tmp" ] || ! tool none etcdutl snapshot status "/snapshot/$tmp"; then
        fail "snapshot verification failed: $container"
        continue
    fi
    chmod 0600 "$dest/$tmp" 2>/dev/null
    if ! mv -f "$dest/$tmp" "$dest/$container.etcd-snapshot"; then
        fail "cannot move the snapshot into place: $container"
        continue
    fi
done
exit "$rc"
