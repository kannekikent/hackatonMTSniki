#!/bin/bash
set -euo pipefail
umask 077

mkdir -p "$XDG_RUNTIME_DIR"
if [[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ]]; then
    exec dbus-run-session -- /bin/bash "$0"
fi
for _ in {1..30}; do
    [[ -S /run/sota-connect/kittend.sock ]] && break
    sleep 1
done
[[ -S /run/sota-connect/kittend.sock ]]
gnome-keyring-daemon --login --components=secrets </run/keyring-auth/unlock >/dev/null
gnome-keyring-daemon --start --components=secrets >/dev/null
dbus-send --session --print-reply --dest=org.freedesktop.secrets /org/freedesktop/secrets \
    org.freedesktop.Secret.Service.ReadAlias string:default | grep -q 'collection/login'
Xvfb "$DISPLAY" -screen 0 1024x768x24 -nolisten tcp &
for _ in {1..30}; do
    [[ -S /tmp/.X11-unix/X88 ]] && break
    sleep 0.1
done
[[ -S /tmp/.X11-unix/X88 ]]
vnc_auth=(-nopw -viewonly)
if [[ -f /run/vnc-auth/vnc.auth ]]; then
    vnc_auth=(-rfbauth /run/vnc-auth/vnc.auth)
fi
x11vnc -display "$DISPLAY" -localhost "${vnc_auth[@]}" -forever -shared -quiet -rfbport 5900 &
websockify --web /usr/share/novnc 6080 127.0.0.1:5900 &
if [[ -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/org.interhive.sota.connect.desktop" ]]; then
    exec /usr/lib/sota-connect/sotavpn --autostart
fi
exec /usr/lib/sota-connect/sotavpn
