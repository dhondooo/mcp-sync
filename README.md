# mcp-sync

Use Claude Code and OpenCode in the same repo without keeping two MCP configs
in step by hand. `.mcp.json` stays the only file anyone edits;
`opencode.jsonc` is generated from it.

```bash
python3 scripts/sync_mcp_config.py --warm   # after adding a server
python3 scripts/sync_mcp_config.py          # rewrite opencode.jsonc
python3 scripts/sync_mcp_config.py --check  # exit 1 if stale (CI, pre-commit)
```

- Translates `stdio` and Streamable HTTP servers, `${VAR}` to `{env:VAR}`
  (inside command arrays too), and `${PWD}/x` to a relative path.
- Refuses what it cannot translate (`sse`, unknown keys, `${VAR:-default}`)
  instead of silently dropping it.
- OpenCode-only settings live in `.mcp.opencode.json`, each with a reason that
  is written into the output.
- `--warm` starts each local server once, one at a time, so parallel
  first-time `npx` installs from several OpenCode processes cannot corrupt the
  cache.

Standard-library Python 3.9+. Tests: `python3 -m unittest discover -s scripts`.

The `sync-mcp-to-opencode` skill tells an agent when to run it and covers the
OpenCode MCP failures that look like broken config.

## Install

```
/plugin marketplace add dhondooo/mcp-sync
/plugin install mcp-sync@dhondooo-mcp-sync
```

Or just copy `scripts/sync_mcp_config.py` into your repo.

Also listed in the [dhondooo/skills](https://github.com/dhondooo/skills) catalogue, which installs any of my plugins from one place.

## Support

Free to use. If it helped and you feel like saying thanks, there's a
[Patreon](https://patreon.com/dhondooo). Entirely optional.

## Licence

MIT
