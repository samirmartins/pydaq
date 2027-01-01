import os
import shutil
import http.server
import socketserver
import threading
from functools import partial
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODE_BIN = shutil.which("node") or "node"
NODE_MODULES = os.environ.get("PYDAQ_NODE_MODULES", str(ROOT / "virtual_lab" / "node_modules"))
WHEELS_CACHE = Path(os.environ.get("PYDAQ_WHEELS_DIR", ROOT / "virtual_lab" / "runtime" / "wheels"))
PYODIDE_CACHE = Path(os.environ.get("PYDAQ_PYODIDE_DIR", ROOT / "virtual_lab" / "runtime" / "pyodide"))


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm",
        ".mjs": "application/javascript",
        ".js": "application/javascript",
        ".css": "text/css",
        ".svg": "image/svg+xml",
        ".woff2": "font/woff2",
        ".whl": "application/octet-stream",
        ".zip": "application/zip",
        ".json": "application/json",
    }

    def end_headers(self):
        # Count HTTP response headers and payloads, including 304 revalidations.
        self.server.responses.append((self.path, sum(map(len, self._headers_buffer)) + 2))
        super().end_headers()

    def copyfile(self, source, outputfile):
        super().copyfile(source, outputfile)
        self.server.responses.append((self.path, source.tell()))

    def log_message(self, format, *args):
        return


class StaticSubpathServer:
    """Serve a directory under a fixed URL subpath like '/virtual-lab/' for E2E tests."""

    def __init__(self, root_dir: Path, subpath: str = "/virtual-lab"):
        self.root_dir = Path(root_dir)
        self.subpath = "/" + subpath.strip("/")
        self._server = None
        self._thread = None
        self.port = 0
        self.responses = []

    def __enter__(self):
        mount_root = self.root_dir.parent
        # Serve mount_root so requests to /virtual-lab/... resolve if root_dir.name == 'virtual-lab'
        handler = partial(_QuietHandler, directory=str(mount_root))

        class _TCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._server = _TCPServer(("127.0.0.1", 0), handler)
        self._server.responses = self.responses
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            # A new origin per browser scenario should not idle for the default half-second on exit.
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self._thread.start()
        return self

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/{self.root_dir.name}/"

    def __exit__(self, exc_type, exc, tb):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
