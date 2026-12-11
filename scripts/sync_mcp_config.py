#!/usr/bin/env python3
"""
Generate OpenCode's config from Claude Code's .mcp.json, so both tools load the same MCP servers.

.mcp.json is the source of truth; OpenCode does not read it. After editing .mcp.json:

    python3 sync_mcp_config.py --warm    # start each local server once, one at a time, then write
    python3 sync_mcp_config.py           # write opencode.jsonc only
    python3 sync_mcp_config.py --check   # exit 1 if opencode.jsonc is stale (for CI or a hook)

Paths default to the current directory: --source .mcp.json, --target opencode.jsonc, and
--overrides .mcp.opencode.json when that file exists. The overrides file holds OpenCode-only
settings, each with the reason, which is written into the output as a comment:

    {"android": {"set": {"codemode": false}, "reason": "screenshot comes back as an image"}}

Only the standard library; Python 3.9+.
"""

import argparse
import json
import os
import re
import select
import subprocess
import sys
import tempfile
import time

ALLOWED_KEYS = {
    "stdio": {"type", "command", "args", "env"},
    "http": {"type", "url", "headers"},
}
ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "sync_mcp_config", "version": "1"}},
}


class SyncError(Exception):
    pass


def translate(value):
    # OpenCode starts local servers in the project directory; {env:PWD} would be the
    # OpenCode server's own working directory instead, so ${PWD} becomes a relative path.
    value = value.replace("${PWD}/", "").replace("${PWD}", ".")
    value = ENV_REF.sub(lambda m: "{env:" + m.group(1) + "}", value)
    if "${" in value:
        raise SyncError(f"Cannot translate {value!r}: OpenCode has no equivalent for this ${{...}} form")
    return value


def translate_server(name, spec, overrides):
    kind = spec.get("type", "stdio")
    if kind not in ALLOWED_KEYS:
        raise SyncError(f"{name}: OpenCode supports stdio and Streamable HTTP servers, not {kind!r}")
    unknown = set(spec) - ALLOWED_KEYS[kind]
    if unknown:
        raise SyncError(f"{name}: no OpenCode translation for {sorted(unknown)}")

    if kind == "stdio":
        server = {"type": "local", "command": [translate(v) for v in [spec["command"], *spec.get("args", [])]]}
        if spec.get("env"):
            server["environment"] = {k: translate(v) for k, v in spec["env"].items()}
    else:
        server = {"type": "remote", "url": translate(spec["url"])}
        if spec.get("headers"):
            server["headers"] = {k: translate(v) for k, v in spec["headers"].items()}

    server.update(overrides.get(name, {}).get("set", {}))
    return server


def render(servers, overrides, source_name):
    lines = [
        f"// Generated from {source_name} by sync_mcp_config.py. Edit {source_name} and re-run; do not edit by hand.",
        f"// OpenCode does not read {source_name}, so this file is how it gets the same servers.",
    ]
    lines += [f"// {name}: {o['reason']}." for name, o in overrides.items() if o.get("reason")]
    config = {"$schema": "https://opencode.ai/config.json", "mcp": {"servers": servers}}
    return "\n".join(lines) + "\n" + json.dumps(config, indent=2, ensure_ascii=False) + "\n"


def build(source, overrides, source_name=".mcp.json"):
    missing = set(overrides) - set(source)
    if missing:
        raise SyncError(f"overrides name servers that are not in {source_name}: {sorted(missing)}")
    for name, o in overrides.items():
        if not isinstance(o.get("set"), dict):
            raise SyncError(f"overrides[{name!r}] needs a \"set\" object")
    return render({name: translate_server(name, spec, overrides) for name, spec in source.items()}, overrides, source_name)


def start_once(spec, timeout=300):
    """Start a local server, wait for its initialize reply, then stop it."""
    with tempfile.TemporaryDirectory() as scratch, tempfile.TemporaryFile("w+") as stderr:
        environ = {**os.environ, "PWD": scratch}

        def expand(value):
            return ENV_REF.sub(lambda m: environ.get(m.group(1), ""), value)

        env = {**environ, **{k: expand(v) for k, v in spec.get("env", {}).items()}}
        command = [expand(v) for v in [spec["command"], *spec.get("args", [])]]
        try:
            proc = subprocess.Popen(
                command, cwd=scratch, env=env, text=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
            )
        except OSError as e:
            return f"failed: {e}"
        proc.stdin.write(json.dumps(INITIALIZE) + "\n")
        proc.stdin.flush()

        result = f"timed out after {timeout}s"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not select.select([proc.stdout], [], [], 1)[0]:
                continue
            line = proc.stdout.readline()
            if not line:
                stderr.seek(0)
                tail = [l for l in stderr.read().splitlines() if l.strip() and "npm warn" not in l.lower()]
                result = f"failed (exit {proc.wait()}): {' | '.join(tail[-2:])[:200]}"
                break
            try:
                if json.loads(line).get("id") == 1:
                    result = "ok"
                    break
            except json.JSONDecodeError:
                continue
        proc.kill()
        proc.wait()
        return result


def warm(source):
    # Every running OpenCode process starts a newly added server at the same moment, and parallel
    # first-time `npx` installs into one cache directory corrupt it. OpenCode then leaves the
    # server failed until it is reconnected, so install each package once, sequentially, first.
    failed = 0
    for name, spec in source.items():
        if spec.get("type", "stdio") != "stdio":
            continue
        values = [spec["command"], *spec.get("args", []), *spec.get("env", {}).values()]
        unset = sorted({ref for v in values for ref in ENV_REF.findall(v)} - set(os.environ) - {"PWD"})
        if unset:
            print(f"  {name:<15} skipped: set {', '.join(unset)} to use this server")
            continue
        result = start_once(spec)
        failed += result != "ok"
        print(f"  {name:<15} {result}")
    return failed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate opencode.jsonc from Claude Code's .mcp.json.")
    parser.add_argument("--source", default=".mcp.json", help="Claude Code MCP config (default: .mcp.json)")
    parser.add_argument("--target", default="opencode.jsonc", help="OpenCode config to write (default: opencode.jsonc)")
    parser.add_argument("--overrides", default=None, help="OpenCode-only settings (default: .mcp.opencode.json if present)")
    parser.add_argument("--check", action="store_true", help="exit 1 if the target is out of date")
    parser.add_argument("--warm", action="store_true", help="start each local server once, one at a time, first")
    args = parser.parse_args(argv)

    with open(args.source, encoding="utf-8") as f:
        source = json.load(f).get("mcpServers", {})
    overrides_path = args.overrides or (".mcp.opencode.json" if os.path.exists(".mcp.opencode.json") else None)
    overrides = {}
    if overrides_path:
        with open(overrides_path, encoding="utf-8") as f:
            overrides = json.load(f)

    try:
        expected = build(source, overrides, os.path.basename(args.source))
    except SyncError as e:
        sys.exit(str(e))

    failed = 0
    if args.warm:
        print("Starting each local server once:")
        failed = warm(source)

    current = None
    if os.path.exists(args.target):
        with open(args.target, encoding="utf-8") as f:
            current = f.read()

    target = os.path.basename(args.target)
    if args.check:
        if current != expected:
            sys.exit(f"{target} is out of date with {os.path.basename(args.source)}; run sync_mcp_config.py")
        print(f"{target} matches ({len(source)} servers)")
    elif current == expected:
        print(f"{target} already matches ({len(source)} servers)")
    else:
        with open(args.target, "w", encoding="utf-8") as f:
            f.write(expected)
        print(f"Wrote {target} ({len(source)} servers)")

    if failed:
        sys.exit(f"{failed} server(s) failed to start; see above")


if __name__ == "__main__":
    main()
