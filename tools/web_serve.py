"""Serve a built folder like a static host, on the loopback interface over plain HTTP.

Usage: web_serve.py [--build-dir DIR] [--port N] [--spa]
DIR and port may be `build_dir` and `port` of `[web]` in crepidoma.toml; port 0 picks a free one.
`/x/` serves x/index.html, `/x` redirects there, anything else answers 404 with <dir>/404.html.
--spa answers routes without a file extension with the root index.html instead (single-page apps).
Exit codes: 0 stopped by Ctrl-C, 1 cannot listen, 2 usage.
"""

import argparse
import mimetypes
import os
import socket
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from web_common import path_setting, setting

HOST = "127.0.0.1"
PLAIN = "text/plain; charset=utf-8"
# Platform MIME tables disagree (Windows reads the registry), so web types are fixed here.
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".xml": "application/xml",
    ".txt": PLAIN,
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".wasm": "application/wasm",
    ".mp4": "video/mp4",
}


def content_type(path: Path) -> str:
    known = TYPES.get(path.suffix.lower())
    return known or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def segments(url_path: str) -> list[str] | None:
    """Path segments of a URL path, or None when it could escape the root."""
    decoded = unquote(url_path)
    if "\x00" in decoded or "\\" in decoded or ":" in decoded:
        return None
    parts = decoded.split("/")
    if ".." in parts:
        return None
    return [part for part in parts if part not in ("", ".")]


def inside(base: Path, path: Path) -> bool:
    return path.is_file() and path.resolve().is_relative_to(base)


def resolve(root: Path, url_path: str, spa: bool = False) -> tuple[str, Path | str | None]:
    """Map a URL path to ("file", path), ("redirect", location) or ("missing", None)."""
    parts = segments(url_path)
    if parts is None:
        return "missing", None
    base = root.resolve()
    target = base.joinpath(*parts)
    index = target / "index.html"
    if url_path.endswith("/") or not parts:
        if inside(base, index):
            return "file", index
    elif inside(base, target):
        return "file", target
    elif inside(base, index):
        # One leading slash: "//name/" would send the browser to another host.
        return "redirect", "/" + url_path.lstrip("/") + "/"
    if spa and parts and "." not in parts[-1] and inside(base, base / "index.html"):
        return "file", base / "index.html"
    return "missing", None


def make_handler(root: Path, spa: bool) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: HTTPStatus, body: bytes, kind: str, location: str = "") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            if location:
                self.send_header("Location", location)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _serve(self) -> None:
            url_path, mark, query = self.path.partition("?")
            kind, found = resolve(root, url_path, spa)
            if kind == "file":
                self._send(HTTPStatus.OK, Path(found).read_bytes(), content_type(Path(found)))
            elif kind == "redirect":
                self._send(HTTPStatus.MOVED_PERMANENTLY, b"", PLAIN, f"{found}{mark}{query}")
            elif (page := root / "404.html").is_file():
                self._send(HTTPStatus.NOT_FOUND, page.read_bytes(), TYPES[".html"])
            else:
                self._send(HTTPStatus.NOT_FOUND, b"Not Found", PLAIN)

        do_GET = _serve
        do_HEAD = _serve

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second process take a port that is already listened on.
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if exclusive := getattr(socket, "SO_EXCLUSIVEADDRUSE", None):
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


def make_server(root: Path, port: int, spa: bool = False) -> ThreadingHTTPServer:
    return Server((HOST, port), make_handler(root, spa))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="web_serve", description=__doc__.splitlines()[0])
    parser.add_argument("--build-dir")
    parser.add_argument("--port", type=int)
    parser.add_argument("--spa", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = path_setting(args.build_dir, "web", "build_dir")
        port = int(setting(args.port, "web", "port") or 0)
        if root is None:
            raise ValueError("no folder: pass --build-dir DIR or set build_dir under [web]")
        if not root.is_dir() or not any(root.iterdir()):
            raise ValueError(f"nothing to serve in {root}")
        if args.spa and not (root / "index.html").is_file():
            raise ValueError(f"--spa needs {root / 'index.html'}")
        if not 0 <= port <= 65535:
            raise ValueError("--port is 0-65535")
    except ValueError as error:
        print(f"serve: {error}", file=sys.stderr)
        return 2
    try:
        server = make_server(root, port, args.spa)
    except OSError as error:
        print(f"serve: cannot listen on {HOST}:{port}: {error}", file=sys.stderr)
        return 1
    print(f"serving {root} http://{HOST}:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
