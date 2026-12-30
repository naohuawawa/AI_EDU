#!/usr/bin/env bash
# Load and boot from the artifact using a new Docker daemon with no route to a registry.
set -euo pipefail

package="$1"
work="$(mktemp -d)"
socket="$work/docker.sock"
pid="$work/docker.pid"
docker_local=(docker --host "unix://$socket")
compose=("${docker_local[@]}" compose -f "$package/compose.yaml")
export EV_DB_PASSWORD="$(openssl rand -hex 24)"
export EV_OBJECT_PASSWORD="$(openssl rand -hex 24)"

cleanup() {
    result=$?
    if [[ -s "$pid" ]]; then
        if [[ "$result" != 0 ]]; then
            "${compose[@]}" ps --all || true
        fi
        "${compose[@]}" down --volumes || true
        sudo kill -TERM "$(sudo cat "$pid")" 2>/dev/null || true
    elif [[ "$result" != 0 ]]; then
        tail -50 "$work/dockerd.log" || true
    fi
}
trap cleanup EXIT

printf 'Verification UTC: %s\n' "$(date -u +%FT%TZ)"
printf 'Runner OS: %s\n' "$(. /etc/os-release; printf '%s' "$PRETTY_NAME")"
cat "$package/BUILD.txt"
(cd "$package" && sha256sum -c SHA256SUMS.txt)

# A dedicated runtime and empty data directory prevent reuse of the runner's preloaded images.
sudo -b unshare --net bash -c '
    ip link set lo up
    exec dockerd --host "unix://$1" --data-root "$2/images" --exec-root "$2/engine" \
        --pidfile "$3" --group "$4" --storage-driver vfs --userland-proxy=true
' bash "$socket" "$work" "$pid" "$(id -gn)" > "$work/dockerd.log" 2>&1

for attempt in {1..60}; do
    if "${docker_local[@]}" info >/dev/null 2>&1; then break; fi
    sleep 1
done
"${docker_local[@]}" version --format 'Offline Docker {{.Server.Version}}'
"${docker_local[@]}" compose version
namespace=(sudo nsenter -t "$(sudo cat "$pid")" -n)
test -z "$("${namespace[@]}" ip -4 route show default)"
test -z "$("${namespace[@]}" ip -6 route show default)"
echo 'PASS: fresh Docker daemon has no IPv4 or IPv6 default route.'
test -z "$("${docker_local[@]}" image ls --quiet)"
echo 'PASS: image store empty before import.'
"${compose[@]}" config --quiet

"${docker_local[@]}" image load --input "$package/evaluation-demo-images.tar.gz"
while read -r image expected platform; do
    actual="$("${docker_local[@]}" image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' "$image")"
    test "$actual" = "$expected $platform"
    printf 'Verified image %s %s\n' "$image" "$actual"
done < "$package/IMAGE-IDS.txt"

"${compose[@]}" up --detach --no-build --pull never --wait --wait-timeout 180
"${compose[@]}" ps
test "$("${compose[@]}" ps --status running --services | sort | paste -sd ',' -)" = evaluation,objects,postgres
"${compose[@]}" exec -T postgres pg_isready -d evaluation_demo -U evaluation
"${compose[@]}" exec -T evaluation python -c 'from urllib.request import urlopen; r=urlopen("http://objects:9000/minio/health/ready",timeout=8); assert r.status==200; print("MinIO health HTTP",r.status)'
ready="$("${namespace[@]}" curl --noproxy '*' --fail --silent --show-error http://127.0.0.1:8916/api/evaluation/ready)"
test "$ready" = '{"ready":true}'
printf 'Evaluation readiness: %s\n' "$ready"
status="$("${namespace[@]}" curl --noproxy '*' --fail --silent --show-error -o /dev/null -w '%{http_code}' http://127.0.0.1:8916/evaluation/)"
test "$status" = 200
printf 'Evaluation workbench HTTP %s\n' "$status"

test -z "$("${namespace[@]}" ip -4 route show default)"
test -z "$("${namespace[@]}" ip -6 route show default)"
echo 'PASS: offline import and startup. PostgreSQL, MinIO and the evaluation workbench are reachable.'
