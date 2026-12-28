#!/usr/bin/env bash
# Adds Kearsage to your app menu (run again if you move the folder).
set -e
DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_ID=io.github.k5031.kearsage  # the window's app ID (main.py), so the taskbar groups it under its pin
mkdir -p "$DATA/applications" "$DATA/icons/hicolor/scalable/apps"
cp "$DIR/app/static/icon.svg" "$DATA/icons/hicolor/scalable/apps/$APP_ID.svg"
cat > "$DATA/applications/$APP_ID.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Kearsage
GenericName=Research paper explainer
Comment=Get the gist of research papers fast
Exec="$DIR/run.sh"
Icon=$APP_ID
Terminal=false
Categories=Education;Science;
Keywords=paper;arxiv;research;ai;
StartupWMClass=$APP_ID
StartupNotify=true
DESK
command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATA/icons/hicolor" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Added Kearsage to your app menu."
