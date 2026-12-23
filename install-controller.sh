#!/bin/sh
set -eu
cd "$(dirname "$0")"
hardware="${FL_USER_DIR:-$HOME/Documents/Image-Line/FL Studio}/Settings/Hardware"
[ -d "$hardware" ] || { echo "FL Studio Hardware folder not found: $hardware" >&2; exit 1; }
dest="$hardware/Blood FL MCP"
if [ -L "$dest" ] || { [ -e "$dest" ] && [ ! -f "$dest/.blood-fl-mcp" ]; }; then
    echo "Refusing to overwrite an unrelated controller at $dest" >&2
    exit 1
fi
mkdir -p "$dest"
touch "$dest/.blood-fl-mcp"
for f in blood_mix.py blood_controls.py blood_fl_actions.py device_BloodFL.py; do
    install -m 644 "controller/$f" "$dest/.$f.new"
    mv -f "$dest/.$f.new" "$dest/$f"
done
echo "Controller installed in $dest"
