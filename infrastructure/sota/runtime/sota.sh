#!/bin/bash
set -euo pipefail
umask 077

gui_image=mts-b23-sota-gui:local
proxy_image=mts-b22-sota-proxy:local
daemon=mts-b22-sota-gui-daemon
gui=mts-b22-sota-gui-login
gateway=mts-b22-sota-sota-vpn-1
uplink=mts-b22-sota-gui-net
model=mts-b22-sota-model

docker_local() { docker --context desktop-linux "$@"; }
exists() { docker_local container inspect "$1" >/dev/null 2>&1; }
running() { [[ $(docker_local inspect --format '{{.State.Running}}' "$1") == true ]]; }
stop_container() {
    if exists "$1" && running "$1"; then docker_local stop --time 8 "$1" >/dev/null; fi
}
remove_container() {
    stop_container "$1"
    if exists "$1"; then docker_local rm "$1" >/dev/null; fi
}
start_container() {
    docker_local update --restart unless-stopped "$1" >/dev/null
    if ! running "$1"; then docker_local start "$1" >/dev/null; fi
}
ensure_network() {
    if ! docker_local network inspect "$1" >/dev/null 2>&1; then
        local options=()
        if [[ "$2" == true ]]; then options+=(--internal); fi
        docker_local network create "${options[@]}" "$1" >/dev/null
    fi
    [[ $(docker_local network inspect --format '{{.Internal}} {{.Driver}}' "$1") == "$2 bridge" ]]
}
verify_images() {
    local image
    for image in "$gui_image" "$proxy_image"; do
        [[ $(docker_local image inspect --format '{{.Os}}/{{.Architecture}}' "$image") == linux/arm64 ]]
    done
}
initialise_profile() {
    local volume
    for volume in ipc state home auth keyring-key; do
        docker_local volume create "mts-b22-gui-$volume" >/dev/null
    done
    if [[ ! -f "$state/viewer-code.txt" ]]; then
        python3 -c 'from secrets import token_hex; print(token_hex(4))' > "$state/viewer-code.txt"
    fi
    docker_local run --rm -i --pull never --network none --read-only --cap-drop ALL --cap-add CHOWN \
        --security-opt no-new-privileges --user 0:0 \
        --mount type=volume,source=mts-b22-gui-auth,target=/auth \
        --mount type=volume,source=mts-b22-gui-home,target=/profile \
        --mount type=volume,source=mts-b22-gui-keyring-key,target=/keyring-auth \
        --entrypoint /bin/bash "$gui_image" -c '
          set -eu
          umask 077
          chown 65532:65532 /profile
          if ! test -s /keyring-auth/unlock; then
              python -c "from secrets import token_hex; print(token_hex(32), end=chr(0))" > /keyring-auth/unlock
              chown 65532:65532 /keyring-auth/unlock
              chmod 0711 /keyring-auth
          fi
          if ! test -s /auth/vnc.auth; then
              IFS= read -r viewer_code
              x11vnc -storepasswd "$viewer_code" /auth/vnc.auth >/dev/null 2>&1
              chown 65532:65532 /auth/vnc.auth
          fi
        ' < "$state/viewer-code.txt"
}
start_daemon() {
    if exists "$daemon"; then
        start_container "$daemon"
    else
        docker_local run -d --name "$daemon" --restart unless-stopped --pull never --platform linux/arm64 \
            --network "$uplink" --publish 127.0.0.1:5195:6080 \
            --read-only --cap-drop ALL --cap-add NET_ADMIN --cap-add NET_RAW --cap-add CHOWN --cap-add FOWNER \
            --security-opt no-new-privileges --device /dev/net/tun --user 0:65532 --log-driver none \
            --tmpfs /tmp:rw,nosuid,nodev,size=16m,mode=1777 \
            --mount type=volume,source=mts-b22-gui-ipc,target=/run/sota-connect \
            --mount type=volume,source=mts-b22-gui-state,target=/var/lib/sota-connect \
            --entrypoint /bin/bash "$gui_image" -c '
              set -eu
              install -d -o root -g b22-sota -m 0750 /run/sota-connect
              install -d -o root -g b22-sota -m 0710 /var/lib/sota-connect
              rm -f /run/sota-connect/kittend.sock
              exec /usr/libexec/sota-connect/kittend --console --socket-group b22-sota \
                --state-dir /var/lib/sota-connect --endpoint /run/sota-connect/kittend.sock
            ' >/dev/null
    fi
    if [[ $(docker_local inspect --format "{{with index .NetworkSettings.Networks \"$model\"}}yes{{end}}" "$daemon") != yes ]]; then
        docker_local network connect --alias sota-vpn --gw-priority -1 "$model" "$daemon"
    fi
}
reuse_shared() {
    local name=$1 image=$2 expected
    exists "$name" || return 1
    expected=$(docker_local image inspect --format '{{.Id}}' "$image")
    if [[ $(docker_local inspect --format '{{.HostConfig.NetworkMode}} {{.Image}}' "$name") != "container:$owner $expected" ]]; then
        remove_container "$name"
        return 1
    fi
    start_container "$name"
}
start_gui() {
    if reuse_shared "$gui" "$gui_image"; then return; fi
    docker_local run -d --name "$gui" --restart unless-stopped --pull never --platform linux/arm64 \
        --network "container:$owner" --read-only --cap-drop ALL --security-opt no-new-privileges \
        --log-driver none --pids-limit 128 --memory 768m \
        --tmpfs /tmp:rw,nosuid,nodev,size=64m,mode=1777 \
        --mount type=volume,source=mts-b22-gui-ipc,target=/run/sota-connect,readonly \
        --mount type=volume,source=mts-b22-gui-state,target=/var/lib/sota-connect \
        --mount type=volume,source=mts-b22-gui-home,target=/home/b22-sota \
        --mount type=volume,source=mts-b22-gui-keyring-key,target=/run/keyring-auth,readonly \
        --mount type=volume,source=mts-b22-gui-auth,target=/run/vnc-auth,readonly "$gui_image" >/dev/null
}
start_gateway() {
    if reuse_shared "$gateway" "$proxy_image"; then return; fi
    printf '%s\n' 'http://127.0.0.1:2080' > "$state/upstream"
    chmod 0644 "$state/upstream"
    docker_local run -d --name "$gateway" --restart unless-stopped --pull never --platform linux/arm64 \
        --network "container:$owner" --read-only --cap-drop ALL --security-opt no-new-privileges \
        --pids-limit 24 --mount "type=bind,src=$state/upstream,dst=/run/secrets/upstream,readonly" \
        --health-cmd 'python -I -B /app/proxy.py health' --health-interval 10s --health-timeout 8s \
        --health-retries 2 "$proxy_image" >/dev/null
}
ensure_product() {
    if [[ -z "${B23_B20_DIR:-}" ]]; then return; fi
    if ! curl -fsS --noproxy '*' --max-time 4 http://127.0.0.1:5188/health >/dev/null; then
        B20_STACK=demo bash "$B23_B20_DIR/stack.sh" start
    fi
    if ! curl -fsS --noproxy '*' --max-time 4 http://127.0.0.1:5186/health >/dev/null; then
        bash "$B23_B20_DIR/coordinator-gateway.sh" start
    fi
}
await_gateway() {
    local step
    for step in {1..25}; do
        if [[ $(docker_local inspect --format '{{.State.Health.Status}}' "$gateway") == healthy ]]; then
            printf '%s\n' 'Sota CONNECT is healthy.'
            return
        fi
        sleep 2
    done
    printf '%s\n' 'Sota CONNECT is unavailable. Leave Gemini worker stopped.' >&2
    return 2
}

case "${1:-}" in
    status)
        docker_local ps -a --filter 'name=mts-b22-sota-' --format '{{.Names}} {{.Status}}'
        ;;
    stop)
        for service in "$gateway" "$gui" "$daemon"; do stop_container "$service"; done
        ;;
    up|recreate-daemon)
        : "${B23_SOTA_STATE:?Set B23_SOTA_STATE to the private B22 gui-session directory}"
        mkdir -p -m 700 "$B23_SOTA_STATE"
        state=$(cd "$B23_SOTA_STATE" && pwd -P)
        [[ $(stat -f '%Lp' "$state") == 700 ]]
        verify_images
        ensure_network "$uplink" false
        ensure_network "$model" true
        if ! exists "$gui"; then initialise_profile; fi
        if [[ "$1" == recreate-daemon ]]; then
            stop_container "$gateway"
            stop_container "$gui"
            remove_container "$daemon"
        fi
        start_daemon
        owner=$(docker_local inspect --format '{{.Id}}' "$daemon")
        start_gui
        start_gateway
        ensure_product
        await_gateway
        ;;
    *) printf '%s\n' 'Usage: sota.sh up|recreate-daemon|status|stop' >&2; exit 2 ;;
esac
