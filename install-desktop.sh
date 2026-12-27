#!/usr/bin/env bash
# Adds Kearsage to your app menu (run again if you move the folder).
set -e
DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
cat > "$APPS/kearsage.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Kearsage
GenericName=Research paper explainer
Comment=Get the gist of research papers fast
Exec="$DIR/run.sh"
Icon=$DIR/app/static/icon.svg
Terminal=false
Categories=Education;Science;
Keywords=paper;arxiv;research;ai;
StartupWMClass=kearsage
StartupNotify=true
DESK
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" >/dev/null 2>&1 || true
echo "Added Kearsage to your app menu."
