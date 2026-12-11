---
name: sync-mcp-to-opencode
description: "Keep OpenCode's MCP servers in step with Claude Code's .mcp.json by generating opencode.jsonc from it, and fix the OpenCode MCP failures that look like broken config. Use when adding, removing or changing an MCP server in a repo used by both Claude Code and OpenCode, when opencode mcp list says No MCP servers configured, when a newly added server fails with command not found or ENOENT after npx, when a local server exits with EBADENGINE, when screenshots from an MCP server come back as text instead of an image, or when setting up a check that the two configs agree. Triggers: \"OpenCode\", \"opencode.jsonc\", \".mcp.json\", \"MCP server\", \"sync MCP\", \"codemode\"."
---

# Sync Claude Code's MCP servers to OpenCode

OpenCode does not read `.mcp.json`. Keep `.mcp.json` as the only file anyone
edits and generate `opencode.jsonc` from it with the script in this plugin
(`scripts/sync_mcp_config.py`, standard-library Python 3.9+).

## Doing it

From the directory that holds `.mcp.json`:

```bash
python3 <plugin>/scripts/sync_mcp_config.py --warm   # after adding a server
python3 <plugin>/scripts/sync_mcp_config.py          # rewrite only
python3 <plugin>/scripts/sync_mcp_config.py --check  # exit 1 if stale; for CI or a pre-commit hook
```

Copy the script into the repo (e.g. `scripts/`) if others will run it, so the
generated header points somewhere that exists.

**What it translates**: `stdio` servers become `type: "local"` with
`command` as one array and `env` as `environment`; `http` servers become
`type: "remote"` with `url` and `headers`. `${NAME}` becomes OpenCode's
`{env:NAME}`, inside command arrays too. `${PWD}/x` becomes the relative path
`x`, because OpenCode starts local servers in the project directory and
`{env:PWD}` would be OpenCode's own working directory.

**What it refuses, loudly**: `sse` servers, any key it has no translation for
(rather than dropping it), and `${NAME:-default}` forms. A refused file is not
written.

**OpenCode-only settings** go in `.mcp.opencode.json`, each with its reason,
which lands in the output as a comment:

```json
{"android": {"set": {"codemode": false}, "reason": "native tools, so `screenshot` comes back as an image the model can see"}}
```

An override naming a server that is not in `.mcp.json` is an error, so a
removed server cannot leave a stale override behind.

## Landmines

**OpenCode's MCP config is `"mcp": {"servers": {...}}`** — server names are not
placed directly under `mcp` (V2 config). The script writes that shape.

**`codemode` is on by default** and wraps a server's tools in Code Mode. Set
`codemode: false` for a server whose tool results must reach the model
directly — e.g. an Android server's `screenshot`, which then comes back as a
viewable image (downscaled; keep `adb exec-out screencap -p` for full
resolution).

**Parallel first-time `npx` installs corrupt the shared cache.** Every running
OpenCode process starts a newly added server at once; their simultaneous
installs fail as `command not found` or `ENOENT`, and OpenCode does not retry a
failed server by itself. `--warm` starts each local server once, one at a time,
before the config changes, so the packages are already installed. To recover a
failed one, reconnect it from `/mcps`.

**The first `opencode mcp list` in a folder OpenCode has not opened prints "No
MCP servers configured"** even when there are some. Run it again.

**OpenCode inherits whatever Node nvm last linked**, often an old major, and
some servers then exit with an `EBADENGINE` error that reads like a config
fault. Put a `PATH` with the right Node first in each local server's `env` in
`.mcp.json` — it is translated through like any other variable.

**Keep credentials out of both files.** Prefer hosted servers with a one-time
sign-in per client (`/mcp` in Claude Code, `/mcps` in OpenCode). For a token a
local server needs, read it at start-up (e.g. `sh -c 'TOKEN="$(gh auth token)"
exec npx -y <server>'`) or reference an environment variable, never a literal.

**A server whose variable is unset stays failed.** `--warm` skips it and says
which variable to set; that is expected, not a sync error.
