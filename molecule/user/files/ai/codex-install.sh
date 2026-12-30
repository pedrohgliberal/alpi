#!/bin/sh
# Stand-in for https://chatgpt.com/codex/install.sh (served by prepare.yml): a fake
# ~/.local/bin/codex, linked into ~/.codex as the real one, and a log of each run. Fails when it
# would ask, and needs tar, as the real one.
set -eu
[ "$(id -u)" -ne 0 ] || { echo "stand-in: run as the user, not root" >&2; exit 1; }
[ "$HOME" = "$(getent passwd "$(id -un)" | cut -d: -f6)" ] || { echo "stand-in: HOME is $HOME" >&2; exit 1; }
[ "${CODEX_NON_INTERACTIVE:-}" = 1 ] || { echo "stand-in: would ask questions" >&2; exit 1; }
command -v tar >/dev/null || { echo "stand-in: tar is required" >&2; exit 1; }
dir="$HOME/.codex/packages/standalone/current/bin"
mkdir -p "$HOME/.local/bin" "$dir"
printf '#!/bin/sh\n[ "$1" != mcp ] || exec python3 /srv/alpi-ai/mcp.py codex "$@"\necho "codex stand-in"\n' > "$dir/codex"
chmod +x "$dir/codex"
ln -sf "$dir/codex" "$HOME/.local/bin/codex"
echo run >> "$HOME/.alpi-installs-codex"
