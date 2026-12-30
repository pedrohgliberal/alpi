#!/bin/sh
# Stand-in for https://opencode.ai/install (served by prepare.yml): a fake ~/.opencode/bin/opencode,
# not linked in ~/.local/bin (the role does it), and a log of each run. Fails when it would edit the
# shell's startup files, and needs tar, as the real one.
set -eu
[ "$(id -u)" -ne 0 ] || { echo "stand-in: run as the user, not root" >&2; exit 1; }
[ "$HOME" = "$(getent passwd "$(id -un)" | cut -d: -f6)" ] || { echo "stand-in: HOME is $HOME" >&2; exit 1; }
[ "$*" = --no-modify-path ] || { echo "stand-in: would edit the startup files" >&2; exit 1; }
command -v tar >/dev/null || { echo "stand-in: tar is required" >&2; exit 1; }
mkdir -p "$HOME/.opencode/bin"
printf '#!/bin/sh\n[ "$1" != mcp ] || exec python3 /srv/alpi-ai/mcp.py opencode "$@"\necho "opencode stand-in"\n' > "$HOME/.opencode/bin/opencode"
chmod +x "$HOME/.opencode/bin/opencode"
echo run >> "$HOME/.alpi-installs-opencode"
