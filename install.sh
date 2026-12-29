#!/bin/sh
# Install the per-user AU05 panel and systemd unit: sh install.sh
# Does not grant device access, start a mapper, or replace an existing installation.
set -eu
cd "$(dirname "$0")"
[ "$(id -u)" -ne 0 ] || { echo '请用普通用户执行。' >&2; exit 1; }
/usr/bin/python3 -B -c 'import tkinter, evdev'
app="$HOME/.local/share/au05-keymap"
unit="$HOME/.config/systemd/user/au05-keymap.service"
entry="$HOME/.local/share/applications/au05-keymap.desktop"
for path in "$app" "$unit" "$entry"; do
    if [ -e "$path" ] || [ -L "$path" ]; then echo "检测到已有安装，未覆盖：$path" >&2; exit 1; fi
done
/usr/bin/python3 - "$entry" <<'PY'
from pathlib import Path
import sys
home=str(Path.home())
if any(c in home for c in '\n\r"`$\\%'):
    raise SystemExit('Unsupported home path')
Path(sys.argv[1]).parent.mkdir(parents=True, exist_ok=True)
Path(sys.argv[1]).write_text(Path('au05-keymap.desktop.in').read_text().replace('HOME_PLACEHOLDER',home))
PY
install -d -m700 "$app"
install -m755 au05.py "$app/au05.py"
install -Dm644 au05-keymap.service "$unit"
systemctl --user daemon-reload
echo '打开应用列表中的 AU05 麦克风改键，点「保存并启用」。'
