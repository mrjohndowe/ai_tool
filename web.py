"""Local web companion. Run directly or launch it from the desktop."""
import argparse
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from core import MODULES, Store, execute, import_csv, render_record
from form_fill import fill_form

ROOT = Path(__file__).parent


def make_server(store, port=8765):
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, data, content_type="application/json; charset=utf-8"):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def valid_host(self):
            return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

        def do_GET(self):
            if not self.valid_host():
                return self.reply(403, {"error": "Invalid host."})
            path = urlsplit(self.path).path
            static = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
            if path in static:
                name, mime = static[path]
                return self.reply(200, (ROOT / "web" / name).read_bytes(), mime+"; charset=utf-8")
            if path == "/api/workspace":
                return self.reply(200, {"modules": MODULES, "records": store.list(), "website": store.setting("website"), "token": token})
            if path.startswith("/api/export/"):
                try:
                    record = store.get(int(path.rsplit("/", 1)[1]))
                    if record:
                        return self.reply(200, render_record(record).encode("utf-8"), "text/plain; charset=utf-8")
                except ValueError:
                    pass
            self.reply(404, {"error": "Not found."})

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            origin = self.headers.get("Origin")
            allowed_origins = (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}")
            if not self.valid_host() or (origin and origin not in allowed_origins) or self.headers.get("X-Workspace-Token") != token:
                # Consume a bounded submitted body before closing the connection so
                # HTTP clients reliably receive the rejection instead of a TCP reset.
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if 0 < length <= 1_000_000:
                        self.connection.settimeout(3)
                        self.rfile.read(length)
                except (ValueError, OSError):
                    pass
                return self.reply(403, {"error": "Unauthorized workspace request."})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 1_000_000:
                    raise ValueError("Invalid request size.")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Expected an object.")
                path = urlsplit(self.path).path
                if path == "/api/run":
                    result = execute(store, data["kind"], data["fields"])
                elif path == "/api/fill":
                    result = fill_form(store, data["fields"], MODULES)
                elif path == "/api/import":
                    result = import_csv(store, data["csv"])
                elif path == "/api/website":
                    website = str(data["url"]).strip()
                    if website and (urlsplit(website).scheme not in ("http", "https") or not urlsplit(website).hostname):
                        raise ValueError("Enter a valid HTTP(S) website URL.")
                    result = store.setting("website", website)
                else:
                    return self.reply(404, {"error": "Not found."})
                self.reply(200, {"result": result})
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                self.reply(400, {"error": str(exc)})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def start_server(store, port=8765):
    server = make_server(store, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db")
    args = parser.parse_args()
    server = make_server(Store(args.db), args.port)
    print(f"AI Tool web workspace: http://127.0.0.1:{server.server_port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
