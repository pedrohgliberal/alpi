#!/bin/sh
# Stand-in for https://herdr.dev/install.sh (served by prepare.yml): a fake ~/.local/bin/herdr and a
# log of each run.
set -eu
[ "$(id -u)" -ne 0 ] || { echo "stand-in: run as the user, not root" >&2; exit 1; }
[ "$HOME" = "$(getent passwd "$(id -un)" | cut -d: -f6)" ] || { echo "stand-in: HOME is $HOME" >&2; exit 1; }
mkdir -p "$HOME/.local/bin"
printf '#!/bin/sh\necho "herdr stand-in"\n' > "$HOME/.local/bin/herdr"
chmod +x "$HOME/.local/bin/herdr"
echo run >> "$HOME/.alpi-installs-herdr"
