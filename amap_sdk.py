"""Run the third-party AMap SDK on a separate loopback origin without photo APIs."""
import os
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl, urlencode
from urllib.request import urlopen

ASSETS = Path(__file__).resolve().parent / "amap_frame"


class _MapHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # The path contains a capability and the query may contain GPS data.

    def _reply(self, data, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "strict-origin")
        self.send_header("Content-Security-Policy", "frame-ancestors " + self.server.parents)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        server = self.server
        url = urlsplit(self.path)
        if self.headers.get("Host") != server.host or not url.path.startswith(server.prefix):
            return self.send_error(404)
        path = url.path[len(server.prefix):]
        if path == "map.html":
            page = (ASSETS / path).read_text(encoding="utf8")
            page = page.replace("__JS_KEY__", server.key).replace("__PARENTS__", server.parents)
            return self._reply(page.encode("utf8"), "text/html; charset=utf-8")
        if path == "map.js":
            return self._reply((ASSETS / path).read_bytes(), "application/javascript; charset=utf-8")
        # JS API 2.0 serviceHost. No photo routes, arbitrary upstream URLs or client secrets.
        if not re.fullmatch(r"_AMapService/v[345]/[a-zA-Z0-9_/-]+", path):
            return self.send_error(404)
        route = path[len("_AMapService"):]
        host = "webapi.amap.com" if route.startswith("/v4/map/styles") else "restapi.amap.com"
        args = [(k, v) for k, v in parse_qsl(url.query, keep_blank_values=True) if k.lower() != "jscode"]
        args.append(("jscode", server.code))
        try:
            with urlopen("https://" + host + route + "?" + urlencode(args), timeout=10) as response:
                data = response.read(4 * 1024 * 1024 + 1)
                if len(data) > 4 * 1024 * 1024:
                    raise ValueError("oversized response")
                mime = response.headers.get_content_type()
        except (OSError, ValueError):
            return self._reply(b'{"status":"0","info":"SERVICE_UNAVAILABLE"}', "application/json", 502)
        self._reply(data, mime)


class AMapSDK:
    def __init__(self):
        self._lock = threading.Lock()
        self._server = None
        self._credentials = None
        key = os.getenv("PHOTO_MAP_AMAP_JS_KEY", "").strip()
        code = os.getenv("PHOTO_MAP_AMAP_JS_CODE", "").strip()
        if key and code and self.valid(key, code):
            self._credentials = key, code

    @property
    def configured(self):
        return bool(self._credentials)

    @staticmethod
    def valid(key, code):
        return all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_-]{8,128}", s)
                   for s in (key, code))

    def configure(self, key="", code=""):
        if (key, code) != ("", "") and not self.valid(key, code):
            raise ValueError("请同时填写高德 JS API Key 和对应的安全密钥")
        with self._lock:
            if self._server:
                self._server.shutdown()
                self._server.server_close()
                self._server = None
            self._credentials = (key, code) if key else None

    def frame_url(self, parent_port):
        with self._lock:
            if not self._credentials:
                return None
            if self._server is None:
                server = ThreadingHTTPServer(("127.0.0.1", 0), _MapHandler)
                server.host = "127.0.0.1:%d" % server.server_port
                server.prefix = "/" + secrets.token_urlsafe(24) + "/"
                server.parents = f"http://127.0.0.1:{parent_port} http://localhost:{parent_port}"
                server.key, server.code = self._credentials
                threading.Thread(target=server.serve_forever, args=(.1,), daemon=True).start()
                self._server = server
            return "http://" + self._server.host + self._server.prefix + "map.html"
