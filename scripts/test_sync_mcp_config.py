"""Tests for sync_mcp_config.py. Run: python3 -m unittest discover -s plugins/mcp-sync/scripts"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sync_mcp_config as s  # noqa: E402

SCRIPT = os.path.join(HERE, "sync_mcp_config.py")


class Translate(unittest.TestCase):
    def test_env_reference_becomes_opencode_form(self):
        self.assertEqual(s.translate("${DATABASE_URL}"), "{env:DATABASE_URL}")

    def test_env_reference_inside_a_longer_string(self):
        self.assertEqual(s.translate("Bearer ${TOKEN}"), "Bearer {env:TOKEN}")

    def test_pwd_becomes_relative(self):
        self.assertEqual(s.translate("${PWD}/local.db"), "local.db")
        self.assertEqual(s.translate("${PWD}"), ".")

    def test_default_form_is_refused_not_mangled(self):
        with self.assertRaises(s.SyncError):
            s.translate("${PORT:-3000}")


class Servers(unittest.TestCase):
    def test_stdio_server(self):
        out = s.translate_server("pg", {"command": "npx", "args": ["-y", "pkg", "${DATABASE_URL}"], "env": {"PATH": "/x:${PATH}"}}, {})
        self.assertEqual(out, {"type": "local", "command": ["npx", "-y", "pkg", "{env:DATABASE_URL}"], "environment": {"PATH": "/x:{env:PATH}"}})

    def test_http_server(self):
        out = s.translate_server("expo", {"type": "http", "url": "https://mcp.example.com/mcp", "headers": {"Authorization": "Bearer ${T}"}}, {})
        self.assertEqual(out, {"type": "remote", "url": "https://mcp.example.com/mcp", "headers": {"Authorization": "Bearer {env:T}"}})

    def test_sse_is_refused(self):
        with self.assertRaises(s.SyncError):
            s.translate_server("old", {"type": "sse", "url": "https://x"}, {})

    def test_unknown_key_is_refused_rather_than_dropped(self):
        with self.assertRaises(s.SyncError):
            s.translate_server("x", {"command": "npx", "cwd": "/tmp"}, {})

    def test_override_is_merged(self):
        out = s.translate_server("android", {"command": "npx"}, {"android": {"set": {"codemode": False}}})
        self.assertIs(out["codemode"], False)


class Build(unittest.TestCase):
    def test_reason_is_written_as_a_comment_and_output_is_json_after_comments(self):
        text = s.build({"a": {"command": "x"}}, {"a": {"set": {"codemode": False}, "reason": "tools direct"}})
        self.assertIn("// a: tools direct.", text)
        body = "\n".join(l for l in text.splitlines() if not l.startswith("//"))
        cfg = json.loads(body)
        self.assertEqual(cfg["mcp"]["servers"]["a"]["codemode"], False)

    def test_override_for_a_missing_server_is_refused(self):
        with self.assertRaises(s.SyncError):
            s.build({"a": {"command": "x"}}, {"b": {"set": {}}})


class Cli(unittest.TestCase):
    def run_cli(self, cwd, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], cwd=cwd, capture_output=True, text=True)

    def test_write_then_check_then_stale(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, ".mcp.json"), "w") as f:
                json.dump({"mcpServers": {"a": {"command": "npx", "args": ["-y", "a"]}}}, f)
            self.assertEqual(self.run_cli(d, "--check").returncode, 1, "missing target must fail --check")
            self.assertEqual(self.run_cli(d).returncode, 0)
            self.assertEqual(self.run_cli(d, "--check").returncode, 0)
            with open(os.path.join(d, ".mcp.json"), "w") as f:
                json.dump({"mcpServers": {"a": {"command": "npx", "args": ["-y", "b"]}}}, f)
            r = self.run_cli(d, "--check")
            self.assertEqual(r.returncode, 1)
            self.assertIn("out of date", r.stderr)

    def test_overrides_file_is_picked_up_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, ".mcp.json"), "w") as f:
                json.dump({"mcpServers": {"a": {"command": "x"}}}, f)
            with open(os.path.join(d, ".mcp.opencode.json"), "w") as f:
                json.dump({"a": {"set": {"codemode": False}, "reason": "r"}}, f)
            self.assertEqual(self.run_cli(d).returncode, 0)
            with open(os.path.join(d, "opencode.jsonc")) as f:
                self.assertIn('"codemode": false', f.read())

    def test_warm_reports_a_server_that_answers_initialize(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "fake_server.py")
            with open(fake, "w") as f:
                f.write("import sys,json\nl=sys.stdin.readline()\nprint(json.dumps({'jsonrpc':'2.0','id':1,'result':{}}),flush=True)\n")
            with open(os.path.join(d, ".mcp.json"), "w") as f:
                json.dump({"mcpServers": {"fake": {"command": sys.executable, "args": [fake]}}}, f)
            r = self.run_cli(d, "--warm")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("fake", r.stdout)
            self.assertIn("ok", r.stdout)

    def test_warm_fails_for_a_server_that_exits(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, ".mcp.json"), "w") as f:
                json.dump({"mcpServers": {"dead": {"command": sys.executable, "args": ["-c", "import sys; sys.exit(3)"]}}}, f)
            r = self.run_cli(d, "--warm")
            self.assertEqual(r.returncode, 1)
            self.assertIn("failed (exit 3)", r.stdout)


if __name__ == "__main__":
    unittest.main()
