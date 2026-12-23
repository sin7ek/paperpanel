#!/bin/sh
# Run as the existing Music service user, not as root.
set -eu
[ "$(id -u)" -ne 0 ] || { echo "Run without sudo."; exit 1; }
[ "$#" -eq 1 ] || { echo "Usage: sh manager/install.sh HOME_ASSISTANT_IPV4"; exit 1; }
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
music="$HOME/paperpanel-music"
manager="$HOME/paperpanel-manager"
units="$HOME/.config/systemd/user"
[ -f "$music/paperpanel.py" ] && [ -f "$music/config.json" ] && [ -s "$music/.ha-token" ] || {
    echo "Existing Music installation and persistent .ha-token required in $music"; exit 1;
}
command -v openssl >/dev/null
systemctl --user show-environment >/dev/null
umask 077
mkdir -p "$manager" "$units"
chmod 700 "$manager"
if [ -e "$manager/update-pending" ]; then
    echo "Resolve the pending update before reinstalling Manager."; exit 1
fi
# Do not overwrite any existing Music code, configuration or tokens.
if [ ! -e "$units/paperpanel-music.service" ]; then
    install -m 644 "$repo/paperpanel-music.service" "$units/paperpanel-music.service"
fi
install -m 600 "$repo/manager/paperpanel_manager.py" "$manager/paperpanel_manager.py"
install -m 644 "$repo/manager/paperpanel-manager.service" "$units/paperpanel-manager.service"
python3 "$manager/paperpanel_manager.py" --init "$1"
systemctl --user daemon-reload
systemctl --user enable paperpanel-music.service
systemctl --user enable --now paperpanel-manager.service
systemctl --user restart paperpanel-manager.service
echo "Manager installed. If Music was started manually, stop that instance first, then:"
echo "systemctl --user start paperpanel-music.service"
