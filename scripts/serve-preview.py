#!/usr/bin/env python3
"""Serve a visual preview to the human as a one-click link (`AV-PREVIEW-001`).

The predicate this script answers, stated before any code reads it:

    Given preview files on this machine (a screenshot, an image, an HTML page or a page folder),
    is there a link the human can click that shows the rendered preview, and nothing else?

A bare path or a `file://` link is not that link: chat clients often refuse to open it, a browser
may block its assets, and nobody has proved that it renders. This helper stages a private copy of
only the given preview files, serves that copy over HTTP on a loopback address under a random path
token, checks the entry page over HTTP itself, and prints the URL. The agent still opens the URL in
a browser and looks at it before sharing it; an HTTP 200 proves delivery, not rendering.

Least privilege, by construction:

- binds a loopback address only and refuses any other host;
- serves a staged copy, so later edits, siblings, dotfiles, and symlink targets are never exposed;
- answers only under a random path token (after an optional readable `--name`), only GET and HEAD, never a directory listing;
- accepts only a loopback `Host` header, which blocks DNS-rebinding pages in the human's browser;
- stops after `--ttl` seconds (default one hour) and deletes the staged copy on exit.

Standard library only, so it runs wherever ai-venture's Python helpers run, on any OS.
Details: `.agents/ai-venture/standards/visual-preview.md`.
"""

from __future__ import annotations

import argparse
import html
import ipaddress
import mimetypes
import os
import re
from pathlib import Path
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_HOST = "127.0.0.1"
DEFAULT_TTL_SECONDS = 3600
INDEX_NAME = "index.html"
HTML_SUFFIXES = {".html", ".htm"}
IMAGE_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".webp": (b"RIFF",),
    ".bmp": (b"BM",),
}


class PreviewError(Exception):
    """A preview that cannot be served safely or does not check out."""


def loopback_host(host: str) -> str:
    """Return the host if it is a literal loopback address, otherwise refuse it."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise PreviewError(f"host must be a literal loopback address, got {host!r}") from exc
    if not address.is_loopback:
        raise PreviewError(f"host {host} is not loopback; previews are served to this machine only")
    return host


def _copy_tree(source: Path, target: Path, skipped: list[str]) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for entry in sorted(source.iterdir()):
        if entry.name.startswith("."):
            skipped.append(f"{entry} (hidden)")
        elif entry.is_symlink():
            skipped.append(f"{entry} (symlink)")
        elif entry.is_dir():
            _copy_tree(entry, target / entry.name, skipped)
        elif entry.is_file():
            shutil.copy2(entry, target / entry.name)


def stage(paths: list[Path], stage_dir: Path) -> tuple[str, list[str]]:
    """Copy only the preview files into stage_dir; return the entry path and skipped entries."""
    skipped: list[str] = []
    resolved = [Path(p) for p in paths]
    for path in resolved:
        if not path.exists():
            raise PreviewError(f"{path} does not exist")
        if path.is_symlink():
            raise PreviewError(f"{path} is a symlink; pass the real preview file or folder")
    directories = [p for p in resolved if p.is_dir()]
    if directories:
        if len(resolved) != 1:
            raise PreviewError("pass either one preview folder or one or more preview files")
        _copy_tree(directories[0], stage_dir, skipped)
        if (stage_dir / INDEX_NAME).is_file():
            return INDEX_NAME, skipped
        files = sorted(p.relative_to(stage_dir).as_posix() for p in stage_dir.rglob("*") if p.is_file())
    else:
        names = [p.name for p in resolved]
        if len(set(names)) != len(names):
            raise PreviewError("two preview files share a name; rename one or use a folder")
        for path in resolved:
            shutil.copy2(path, stage_dir / path.name)
        files = sorted(names)
        if len(files) == 1:
            return files[0], skipped
        if INDEX_NAME in files:
            return INDEX_NAME, skipped
    if not files:
        raise PreviewError("no preview files to serve")
    (stage_dir / INDEX_NAME).write_text(gallery(files), encoding="utf-8")
    return INDEX_NAME, skipped


def gallery(files: list[str]) -> str:
    """An entry page that shows every image inline and links every other file."""
    items = []
    for name in files:
        href = html.escape(urllib.parse.quote(name))
        label = html.escape(name)
        mime = mimetypes.guess_type(name)[0] or ""
        if mime.startswith("image/"):
            items.append(f'<figure><img src="{href}" alt="{label}"><figcaption>{label}</figcaption></figure>')
        else:
            items.append(f'<p><a href="{href}">{label}</a></p>')
    return (
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"><title>Preview</title>"
        "<style>body{font-family:sans-serif;margin:2rem}img{max-width:100%;border:1px solid #ccc}"
        "figure{margin:0 0 2rem}</style></head><body>\n"
        + "\n".join(items)
        + "\n</body></html>\n"
    )


def make_handler(stage_dir: Path, token: str, port_holder: dict):
    prefix = f"/{token}/"

    class PreviewHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(stage_dir), **kwargs)

        def _allowed(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            port = port_holder.get("port")
            allowed = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
            if host not in allowed:
                self.send_error(403, "Host not allowed")
                return False
            path = urllib.parse.urlsplit(self.path).path
            if not path.startswith(prefix):
                self.send_error(404)
                return False
            self.path = "/" + self.path[len(prefix):]
            return True

        def do_GET(self):  # noqa: N802 - http.server naming
            if self._allowed():
                super().do_GET()

        def do_HEAD(self):  # noqa: N802 - http.server naming
            if self._allowed():
                super().do_HEAD()

        def list_directory(self, path):
            self.send_error(404)
            return None

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            super().end_headers()

        def log_message(self, format, *args):  # noqa: A002 - http.server signature
            return

    return PreviewHandler


class PreviewServer:
    """A loopback-only server for one staged preview."""

    def __init__(self, paths: list[Path], host: str = DEFAULT_HOST, port: int = 0, name: str = ""):
        self.host = loopback_host(host)
        self.stage_dir = Path(tempfile.mkdtemp(prefix="av-preview-"))
        os.chmod(self.stage_dir, 0o700)
        try:
            self.entry, self.skipped = stage(paths, self.stage_dir)
        except Exception:
            shutil.rmtree(self.stage_dir, ignore_errors=True)
            raise
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        token = secrets.token_hex(6)
        self.token = f"{slug}-{token}" if slug else token
        port_holder: dict = {}
        server_class = type(
            "LoopbackServer",
            (ThreadingHTTPServer,),
            {"address_family": socket.AF_INET6 if ":" in self.host else socket.AF_INET},
        )
        server_class.daemon_threads = True
        self.httpd = server_class((self.host, port), make_handler(self.stage_dir, self.token, port_holder))
        self.port = self.httpd.server_address[1]
        port_holder["port"] = self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}/{self.token}/"

    @property
    def url(self) -> str:
        if self.entry == INDEX_NAME:
            return self.base_url
        return self.base_url + urllib.parse.quote(self.entry)

    def start(self) -> "PreviewServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(self.stage_dir, ignore_errors=True)

    def check(self) -> str:
        """Fetch the entry and every staged image over HTTP; return a one-line result."""
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(self.url, timeout=10) as response:
                status, mime, body = response.status, response.headers.get_content_type(), response.read()
        except urllib.error.URLError as exc:
            raise PreviewError(f"entry page did not load: {exc}") from exc
        if status != 200 or not body:
            raise PreviewError(f"entry page returned HTTP {status} with {len(body)} bytes")
        expected = mimetypes.guess_type(self.entry)[0]  # index.html for a folder URL
        if expected and mime != expected:
            raise PreviewError(f"entry page served as {mime}, expected {expected}")
        images = 0
        for path in sorted(self.stage_dir.rglob("*")):
            signatures = IMAGE_SIGNATURES.get(path.suffix.lower())
            if not signatures or not path.is_file():
                continue
            relative = path.relative_to(self.stage_dir).as_posix()
            with opener.open(self.base_url + urllib.parse.quote(relative), timeout=10) as response:
                data = response.read(16)
            if not data.startswith(signatures):
                raise PreviewError(f"{relative} is not a valid {path.suffix} image")
            images += 1
        try:
            opener.open(f"http://{self.base_url.split('/')[2]}/", timeout=10)
            raise PreviewError("server answered outside its preview token")
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise PreviewError(f"unexpected HTTP {exc.code} outside the preview token") from exc
        return f"HTTP 200, {mime}, {len(body)} bytes; {images} image(s) intact"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+", type=Path, help="preview files, or one preview folder")
    parser.add_argument("--host", default=DEFAULT_HOST, help="loopback address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="port (default: a free one)")
    parser.add_argument(
        "--ttl", type=int, default=DEFAULT_TTL_SECONDS,
        help="stop after this many seconds (default 3600; 0 runs until interrupted)",
    )
    parser.add_argument("--name", default="", help="readable URL label, e.g. status-icon-options")
    parser.add_argument("--open", action="store_true", help="also open the URL in the default browser")
    parser.add_argument("--check-only", action="store_true", help="check the preview, then stop")
    args = parser.parse_args(argv)

    try:
        server = PreviewServer(args.paths, host=args.host, port=args.port, name=args.name).start()
    except (PreviewError, OSError) as exc:
        print(f"serve-preview: {exc}", file=sys.stderr)
        return 1
    try:
        result = server.check()
        for entry in server.skipped:
            print(f"Skipped (not served): {entry}")
        print(f"Preview URL: {server.url}")
        print(f"HTTP check: {result}")
        if args.check_only:
            return 0
        lifetime = f"for {args.ttl} s" if args.ttl else "until interrupted"
        print(f"Serving a staged copy on loopback only, {lifetime}. Share the URL only while it runs.")
        print("Next: open the URL in a browser and confirm the preview renders before sharing it.")
        sys.stdout.flush()
        if args.open:
            import webbrowser

            webbrowser.open(server.url)
        deadline = time.monotonic() + args.ttl if args.ttl else None
        while deadline is None or time.monotonic() < deadline:
            time.sleep(0.5)
        print("Preview server stopped: time limit reached. The URL no longer works.")
        return 0
    except PreviewError as exc:
        print(f"serve-preview: check failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Preview server stopped. The URL no longer works.")
        return 0
    finally:
        server.stop()


if __name__ == "__main__":
    sys.exit(main())
