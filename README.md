# snip

A screenshot and annotation tool for Linux, modeled on the Windows Snipping Tool.

Press Shift+Super+S, pick a region, and draw with a red pen or yellow marker. Every stroke goes straight to the clipboard.

One Python file. Only needs `python3-gi` and `gir1.2-gtk-4.0`. Tested on Ubuntu 26.04 / GNOME 50 / Wayland.

## Install

```sh
./install.sh              # ~/.local/bin/snip, app entry, Shift+Super+S
./install.sh --uninstall
```

## Keys

| Key        | Action                           |
|------------|----------------------------------|
| 1 / 2      | pen / marker                     |
| Shift+drag | straight line                    |
| Ctrl+Z     | undo                             |
| Ctrl+S     | save a copy next to the original |
| Esc        | close                            |

Run `snip file.png` to draw on an existing image.
