"""Stand-in for the agents' 'mcp' commands (called by their stand-ins: mcp.py <agent> mcp add|remove …), doing
what the real ones did on 2026-12-30: claude refuses a name it has, agy and opencode overwrite it, opencode has no
remove. Any call logged. codex: always an error, since the real one waits for a login."""
import json
import pathlib
import sys

agent, args = sys.argv[1], sys.argv[3:]
home = pathlib.Path.home()
with open(home / ".alpi-mcp-calls", "a") as log:
    log.write(f"{agent} {' '.join(args)}\n")
path = home / {"claude": ".claude.json", "agy": ".gemini/config/mcp_config.json"}.get(agent, ".config/opencode/opencode.json")
if agent == "codex" or (agent == "opencode" and args[0] != "add"):
    sys.exit("stand-in: not a command to call")
if agent == "opencode" and path.with_suffix(".jsonc").exists():
    path = path.with_suffix(".jsonc")
text = path.read_text() if path.exists() else "{}"
data = json.loads("\n".join(line for line in text.splitlines() if not line.strip().startswith("//")))
servers = data.setdefault("mcp", {}).setdefault("servers", {}) if agent == "opencode" else data.setdefault("mcpServers", {})
verb, rest = args[0], args[1:]
url = None
if rest[:2] == ["-s", "user"]:
    rest = rest[2:]
elif agent == "claude":
    sys.exit("stand-in: not in the user scope")
if rest[0] == "--global":
    rest = rest[1:]
elif agent == "opencode":
    sys.exit("stand-in: not the global configuration")
if rest[:2] == ["-t", "http"]:
    rest = rest[2:]
if rest[0] == "--url":
    url, rest = rest[1], rest[2:]
name, rest = rest[0], rest[1:]
if verb == "remove":
    del servers[name]
elif agent == "claude" and name in servers:
    sys.exit(f"MCP server {name} already exists in user config")
else:
    command = rest[1:] if rest[:1] == ["--"] else None
    url = url or (None if command else rest[0])
    if agent == "opencode":
        servers[name] = {"type": "remote", "url": url} if url else {"type": "local", "command": command}
    elif agent == "agy":
        servers[name] = {"serverUrl": url, "disabled": False} if url else {"command": command[0], "args": command[1:], "disabled": False}
    else:
        servers[name] = {"type": "http", "url": url} if url else {"type": "stdio", "command": command[0], "args": command[1:], "env": {}}
path.parent.mkdir(parents=True, exist_ok=True)
comments = "".join(line + "\n" for line in text.splitlines() if line.strip().startswith("//"))
new = not path.exists()
path.write_text(comments + json.dumps(data, indent=2) + "\n")
if new and agent != "opencode":
    path.chmod(0o600)  # as claude and agy create theirs
