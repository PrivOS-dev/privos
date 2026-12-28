#!/bin/bash
# Terminal (kitty) and the system summary (fastfetch with the PrivOS logo). Runs in the chroot, idempotent.
set -euo pipefail
B=/recipes/branding

[ -x /usr/bin/kitty ] && [ -x /usr/bin/fastfetch ] || { echo "terminal: kitty or fastfetch is missing (run ./stage3.sh C)" >&2; exit 1; }

# kitty: system-wide settings (the user's ~/.config/kitty/kitty.conf is merged on top)
install -Dm644 $B/session/kitty.conf /etc/xdg/kitty/kitty.conf
# The launcher entry starts kitty with --single-instance, like Super+Enter: all windows share one process (RAM)
d=/usr/share/applications/kitty.desktop
sed -i 's/^Exec=kitty$/Exec=kitty --single-instance/; s/^GenericName=.*/GenericName=Terminal/' "$d"
grep -q '^Exec=kitty --single-instance$' "$d"
# The build leaves no personal settings behind
rm -rf /root/.config

# fastfetch: system-wide config (the user's ~/.config/fastfetch/config.jsonc wins), the logo in two sizes,
# the privos-fetch wrapper (picks the logo by terminal size) and the hook that shows it after login / in new windows
install -Dm644 $B/fastfetch/config.jsonc    /etc/xdg/fastfetch/config.jsonc
install -Dm644 $B/fastfetch/logo.txt        /usr/share/privos/fastfetch/logo.txt
install -Dm644 $B/fastfetch/logo-small.txt  /usr/share/privos/fastfetch/logo-small.txt
install -Dm755 $B/bin/privos-fetch          /usr/bin/privos-fetch
install -Dm644 $B/session/fetch-hook        /usr/lib/privos/fetch-hook
# the prompt of terminal windows (~/.bashrc and /etc/profile read it)
install -Dm644 $B/session/prompt            /usr/lib/privos/prompt
echo "terminal: ok ($(kitty --version), $(fastfetch --version))"
