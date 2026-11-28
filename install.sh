#!/bin/sh
# Install snip for the current user and bind it to Shift+Super+S.
# ./install.sh --uninstall removes all three again.
set -eu

APP_ID=io.github.jldc.snip
BIN="$HOME/.local/bin/snip"
DESKTOP="$HOME/.local/share/applications/$APP_ID.desktop"
KEYS=org.gnome.settings-daemon.plugins.media-keys
KEY_PATH=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/snip/
KEY="$KEYS.custom-keybinding:$KEY_PATH"

# Add or remove our path in the custom-keybindings list, leaving others alone.
edit_list() {
    current=$(gsettings get "$KEYS" custom-keybindings)
    updated=$(python3 -c '
import ast, sys
op, path, raw = sys.argv[1:]
paths = ast.literal_eval(raw.replace("@as ", ""))
paths = [p for p in paths if p != path] + ([path] if op == "add" else [])
print(repr(paths))' "$1" "$KEY_PATH" "$current")
    gsettings set "$KEYS" custom-keybindings "$updated"
}

if [ "${1:-}" = "--uninstall" ]; then
    edit_list remove
    gsettings reset-recursively "$KEY"
    rm -f "$BIN" "$DESKTOP"
    echo "snip removed"
    exit 0
fi

install -Dm755 "$(dirname "$0")/snip.py" "$BIN"

mkdir -p "$(dirname "$DESKTOP")"
cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Snip
Comment=Screenshot, mark it up, paste it
Exec=$BIN
Icon=org.gnome.Screenshot
Categories=Utility;
EOF

edit_list add
gsettings set "$KEY" name "Snip"
gsettings set "$KEY" command "$BIN"
gsettings set "$KEY" binding "<Shift><Super>s"

echo "snip installed: Shift+Super+S"
