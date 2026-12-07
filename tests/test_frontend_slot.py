"""Contracts for the native frontend slot, HTTP boundaries, and CLI wiring."""

import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from shinobu_core.core.kernel import ShinobuKernel
from shinobu_core.server import cli
from shinobu_core.server.daemon import DaemonServer, _DaemonRequestHandler
from shinobu_core.ui.frontend_slot import (
    guess_static_content_type, is_reserved_route, parse_single_byte_range,
    select_frontend, static_file,
)
from shinobu_core.ui.web_console import render_console_html


class TestFrontendSlot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.front = self.root / "frontend"
        self.front.mkdir()
        (self.front / "index.html").write_text("external shell", encoding="utf-8")
        self.enterContext(patch.dict(os.environ, {"SHINOBU_FRONTEND_DIR": ""}))

    def test_selection_priority_and_manifest_failures(self):
        home = self.root / "home"
        default = home / "frontend"
        default.mkdir(parents=True)
        (default / "index.html").write_text("home shell", encoding="utf-8")
        (default / "manifest.json").write_text('{"active": true}', encoding="utf-8")
        self.assertEqual(select_frontend(home=home)["directory"], str(default.resolve()))
        self.assertEqual(select_frontend(home=home, manifest_dir=self.root / "missing")["mode"], "builtin")
        manifest = self.front / "manifest.json"
        manifest.write_text('{"active": true}', encoding="utf-8")
        self.assertEqual(select_frontend(home=home, manifest_dir=self.front), {
            "mode": "external", "source": "manifest",
            "directory": str(self.front.resolve()), "reason": None,
        })
        with patch.dict(os.environ, {"SHINOBU_FRONTEND_DIR": str(default)}):
            self.assertEqual(select_frontend(manifest_dir=self.front)["source"], "environment")
            self.assertEqual(select_frontend(self.front)["source"], "argument")
            self.assertEqual(select_frontend(self.root / "missing")["reason"], "missing safe index.html")
        for contents, reason in [('{}', "external frontend inactive"),
                                 ('{"active": false}', "external frontend inactive"),
                                 ('{"active": 1}', "external frontend inactive"),
                                 ('[true]', "invalid manifest.json"),
                                 ('{', "invalid manifest.json")]:
            with self.subTest(contents=contents):
                manifest.write_text(contents, encoding="utf-8")
                self.assertEqual(select_frontend(manifest_dir=self.front), {
                    "mode": "builtin", "reason": reason, "directory": None,
                })
        manifest.write_bytes(b"\xff")
        self.assertEqual(select_frontend(manifest_dir=self.front)["reason"], "invalid manifest.json")
        manifest.write_text('{}', encoding="utf-8")
        for error in (ValueError("JSON integer exceeds parser limit"), RecursionError("JSON nesting exceeds parser limit")):
            with self.subTest(error=error), patch("shinobu_core.ui.frontend_slot.json.loads", side_effect=error):
                self.assertEqual(select_frontend(manifest_dir=self.front)["reason"], "invalid manifest.json")
        manifest.unlink()
        self.assertEqual(select_frontend(manifest_dir=self.front)["mode"], "builtin")
        self.assertEqual(select_frontend()["mode"], "builtin")

    def test_static_paths_and_symlink_escape(self):
        self.assertEqual(static_file(self.front, "/?v=1"), (self.front / "index.html").resolve())
        for path in ("/../index.html", "/%2e%2e/index.html", "/%252e%252e/index.html",
                     "/a\\b", "/a:b", "//host/index.html", "/%00", "/missing",
                     "index.html", "https://example.invalid/index.html", "/a%25b"):
            with self.subTest(path=path):
                self.assertIsNone(static_file(self.front, path))
        outside = self.root / "outside.html"
        outside.write_text("secret", encoding="utf-8")
        with patch.object(Path, "resolve", side_effect=[self.front.resolve(), outside.resolve()]):
            self.assertIsNone(static_file(self.front, "/escape.html"))

    def test_mime_and_reserved_normalization(self):
        for ext, mime in {".js": "application/javascript; charset=utf-8",
                          ".mjs": "application/javascript; charset=utf-8",
                          ".css": "text/css; charset=utf-8",
                          ".svg": "image/svg+xml; charset=utf-8",
                          ".wasm": "application/wasm", ".vrm": "model/gltf-binary"}.items():
            with self.subTest(ext=ext), patch("mimetypes.guess_type", return_value=("text/plain", None)):
                self.assertEqual(guess_static_content_type(Path("asset" + ext.upper())), mime)
        for path in ("/ui/", "/health?x=1", "/state", "/events", "/chat", "/sleep",
                     "/mcp", "/v1", "/v1/models", "/api/compat", "/api/", "/%75i"):
            self.assertTrue(is_reserved_route(path), path)
        self.assertFalse(is_reserved_route("/apiary.js"))

    def test_range_parser(self):
        for header, result in {"bytes=0-3": (0, 3), "bytes=4-": (4, 9),
                               "bytes=-3": (7, 9), "bytes=-30": (0, 9),
                               "bytes=0-99": (0, 9), "": None, "items=0-3": None,
                               "bytes=0-1,4-5": None, "bytes=oops": None}.items():
            self.assertEqual(parse_single_byte_range(header, 10), result, header)
        for header, size in (("bytes=10-", 10), ("bytes=5-3", 10),
                             ("bytes=-0", 10), ("bytes=0-0", 0)):
            with self.subTest(header=header), self.assertRaises(ValueError):
                parse_single_byte_range(header, size)

    def make_daemon(self, **kwargs):
        daemon, store = cli.build_daemon(ShinobuKernel(home=self.root / "home"),
                                         engine_name="mock", port=0, **kwargs)
        self.addCleanup(store.close)
        self.addCleanup(daemon.stop)
        return daemon

    def request(self, daemon, path, method="GET", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", daemon.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
            with conn.getresponse() as response:
                return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def test_http_static_head_range_and_errors(self):
        payload = bytes(range(256)) * 1024
        (self.front / "video.mp4").write_bytes(payload)
        (self.front / "app.js").write_text("export {};", encoding="utf-8")
        daemon = self.make_daemon(frontend_dir=self.front)
        daemon.start(start_heartbeat=False)
        for method in ("GET", "HEAD"):
            status, headers, body = self.request(daemon, "/", method)
            self.assertEqual(status, 200)
            self.assertEqual(body, b"external shell" if method == "GET" else b"")
            self.assertEqual(headers["Accept-Ranges"], "bytes")
            self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(self.request(daemon, "/app.js")[1]["Content-Type"],
                         "application/javascript; charset=utf-8")
        for path in ("/../outside", "/%2e%2e/outside", "/%252e%252e/outside", "//index.html", "/a\\b",
                     "/a:b", "/%00", "/missing"):
            status, _, body = self.request(daemon, path)
            self.assertEqual((status, json.loads(body)),
                             (403, {"error": "unsafe_or_missing_static_file"}))
        self.assertEqual(self.request(daemon, "/missing", "HEAD")[::2], (403, b""))
        status, headers, body = self.request(daemon, "/video.mp4", headers={"Range": "bytes=0-3"})
        self.assertEqual((status, headers["Content-Range"], body),
                         (206, f"bytes 0-3/{len(payload)}", payload[:4]))
        self.assertEqual(self.request(daemon, "/video.mp4")[2], payload)
        status, headers, body = self.request(daemon, "/video.mp4", "HEAD", {"Range": "bytes=-4"})
        self.assertEqual((status, headers["Content-Length"], body), (206, "4", b""))
        for method in ("GET", "HEAD"):
            status, headers, body = self.request(daemon, "/video.mp4", method, {"Range": "bytes=999999-"})
            self.assertEqual((status, headers["Content-Range"]), (416, f"bytes */{len(payload)}"))
            self.assertEqual(body, b"")
        self.assertEqual(self.request(daemon, "/video.mp4", headers={"Range": "bytes=0-1,4-5"})[0], 200)

    def test_reserved_routes_compat_and_builtin_fallback(self):
        daemon = self.make_daemon(frontend_dir=self.front)
        daemon.start(start_heartbeat=False)
        for path in ("/health", "/state", "/events", "/api/compat", "/v1/models",
                     "/chat", "/sleep", "/mcp", "/api/unknown"):
            target = self.front / path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("shadow", encoding="utf-8")
            self.assertEqual(self.request(daemon, path)[0], 401, path)
            self.assertEqual(self.request(daemon, path, "HEAD")[::2], (405, b""), path)
        (self.front / "v1" / "models").unlink()
        (self.front / "v1").rmdir()
        (self.front / "v1").write_text("shadow", encoding="utf-8")
        self.assertEqual(self.request(daemon, "/v1")[0], 401)
        self.assertEqual(self.request(daemon, "/v1", "HEAD")[::2], (405, b""))
        (self.front / "ui").write_text("shadow", encoding="utf-8")
        for method in ("GET", "HEAD"):
            status, _, body = self.request(daemon, "/ui", method)
            self.assertEqual(status, 200)
            self.assertEqual(body, render_console_html().encode() if method == "GET" else b"")
        status, _, raw = self.request(daemon, "/api/compat", headers={"Authorization": f"Bearer {daemon.token}"})
        data = json.loads(raw)
        self.assertEqual(status, 200)
        self.assertEqual(data["avatar_url"], daemon.url + "/api/avatar")
        self.assertEqual(data["tts_url"], daemon.url + "/api/tts")
        self.assertEqual(data["frontend"], daemon.frontend)
        self.assertTrue({"openai_base_url", "model", "api_key", "events_url", "bubble_url",
                         "mcp_config_exists", "mcp_config_path", "frontends"} <= data.keys())
        daemon.stop()
        for contents in (None, '{"active": false}', '{', '{"active": true}'):
            if contents is not None:
                (self.front / "manifest.json").write_text(contents, encoding="utf-8")
            if contents == '{"active": true}':
                (self.front / "index.html").unlink()
            daemon.frontend = select_frontend(manifest_dir=self.front)
            daemon.start(start_heartbeat=False)
            for path in ("/", "/ui"):
                self.assertEqual(self.request(daemon, path)[2], render_console_html().encode())
                self.assertEqual(self.request(daemon, path, "HEAD")[0], 200)
            daemon.stop()

    def test_downstream_extension_and_frontend_copy(self):
        class Handler(_DaemonRequestHandler):
            def do_GET(self):
                self._send_json(200, {"custom": True})

        base = self.make_daemon()
        (self.front / "manifest.json").write_text('{"active": true}', encoding="utf-8")
        selected = DaemonServer(base.orchestrator, base.state_machine,
                                frontend_manifest_dir=self.front)
        self.assertEqual(selected.frontend["source"], "manifest")
        self.assertEqual(selected.frontend["directory"], str(self.front.resolve()))
        frontend = select_frontend(self.front)
        daemon = DaemonServer(base.orchestrator, base.state_machine, home=base.home,
                              frontend=frontend, handler_cls=Handler, daemon_threads=False)
        frontend["mode"] = "builtin"
        self.assertEqual(daemon.frontend["mode"], "external")
        self.addCleanup(daemon.stop)
        daemon.start(start_heartbeat=False)
        self.assertFalse(daemon._httpd.daemon_threads)
        self.assertEqual(json.loads(self.request(daemon, "/")[2]), {"custom": True})

    def test_cli_parser_build_and_commands(self):
        parser = cli.build_parser()
        self.assertIsNone(parser.parse_args(["serve"]).frontend_dir)
        self.assertIsNone(parser.parse_args(["ui"]).frontend_dir)
        real = self.make_daemon(frontend_dir=self.front)
        self.assertEqual(real.frontend["directory"], str(self.front.resolve()))
        for command in (["serve"], ["ui", "--start", "--no-open", "--json"]):
            args = parser.parse_args(command + ["--frontend-dir", str(self.front)])
            daemon, store = Mock(), Mock()
            daemon.frontend = real.frontend
            daemon.is_running = False
            daemon.start.return_value = {"url": "http://127.0.0.1:8765", "pid": 1, "token": "test"}
            output = io.StringIO()
            with patch.object(cli, "build_daemon", return_value=(daemon, store)) as build, \
                    patch("shinobu_core.ui.client.discover_endpoint", return_value=None), \
                    patch.dict(os.environ, {"SHINOBU_REMOTE_URL": ""}), \
                    contextlib.redirect_stdout(output):
                self.assertEqual(args.func(args, ShinobuKernel(home=self.root / "cli")), 0)
            self.assertEqual(build.call_args.kwargs["frontend_dir"], str(self.front))
            daemon.stop.assert_called_once()
            store.close.assert_called_once()
            if command[0] == "ui":
                self.assertEqual(json.loads(output.getvalue())["frontend"], real.frontend)
            else:
                self.assertIn("frontend=external", output.getvalue())
        for as_json in (False, True):
            output = io.StringIO()
            args = parser.parse_args(["compat"] + (["--json"] if as_json else []))
            with patch.object(cli, "discover_endpoint", return_value=daemon.start.return_value), \
                    patch.object(cli, "_is_daemon_healthy", return_value=True), \
                    contextlib.redirect_stdout(output):
                self.assertEqual(args.func(args, ShinobuKernel(home=self.root / "cli")), 0)
            if as_json:
                self.assertEqual(json.loads(output.getvalue())["avatar_url"], "http://127.0.0.1:8765/api/avatar")
                self.assertEqual(json.loads(output.getvalue())["tts_url"], "http://127.0.0.1:8765/api/tts")
            else:
                self.assertIn("Avatar URL", output.getvalue())
                self.assertIn("TTS URL", output.getvalue())


if __name__ == "__main__":
    unittest.main()
