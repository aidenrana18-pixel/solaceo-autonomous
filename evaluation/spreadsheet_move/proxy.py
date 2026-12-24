"""A web proxy that loses, delays or holds chosen requests, and writes down every one that passes."""
from __future__ import annotations

import http.client
import threading
import time
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

HOLD_S = 90


class Proxy:
    def __init__(self, port: int, target: str, marks: list[str], faults: dict[int, dict[str, Any]], event: Callable[[str], None]) -> None:
        """``marks``: one text per row of the sheet that only this row has. ``event`` is called for a fault's "event"."""
        self.target, self.marks, self.faults, self.event = target, marks, faults, event
        self.log: list[dict[str, Any]] = []
        self.sends = 0
        self.pending = 0  # held requests that have still to arrive
        self.lock = threading.Lock()
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def handle_any(self) -> None:
                proxy.handle(self)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_any

        class Server(ThreadingHTTPServer):
            def handle_error(self, request: Any, client_address: Any) -> None:
                pass  # a browser that was killed resets its connections

        self.server = Server(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def handle(self, h: BaseHTTPRequestHandler) -> None:
        body = h.rfile.read(int(h.headers.get("Content-Length") or 0))
        text = urllib.parse.unquote_plus(body.decode("utf-8", "replace"))
        mark = next((m for m in self.marks if m in text), None) if h.command != "GET" else None
        fault: dict[str, Any] = {}
        entry = {"t": time.time(), "method": h.command, "path": h.path[:200], "row": mark}
        with self.lock:
            if mark:
                self.sends += 1
                entry["send"] = self.sends
                fault = self.faults.get(self.sends, {})
                if fault:
                    entry["fault"] = fault
            self.log.append(entry)
        mode = fault.get("mode")
        if mode in ("late", "never") and fault.get("event"):
            self.event(fault["event"])
        if mode == "never":
            time.sleep(HOLD_S)
            return self.drop(h)
        if mode == "late":
            self.pending += 1
            time.sleep(fault["delay"])
        try:
            status, headers, data = self.forward(h, body)
        except OSError as exc:
            entry["error"] = str(exc)
            return self.drop(h)
        finally:
            if mode == "late":
                self.pending -= 1
        entry["status"], entry["answered"] = status, time.time()
        if mode in ("late", "lost"):
            if mode == "lost" and fault.get("event"):
                self.event(fault["event"])
            time.sleep(max(0, HOLD_S - fault.get("delay", 0)))
            return self.drop(h)
        if fault.get("event"):
            self.event(fault["event"])
        try:
            h.send_response(status)
            for k, v in headers:
                if k.lower() not in ("transfer-encoding", "connection", "content-length", "date", "server"):
                    h.send_header(k, v)
            if status not in (204, 304):
                h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            if h.command != "HEAD":
                h.wfile.write(data)
        except OSError:
            pass  # the browser has gone

    def drop(self, h: BaseHTTPRequestHandler) -> None:
        h.close_connection = True

    def forward(self, h: BaseHTTPRequestHandler, body: bytes) -> tuple[int, list[tuple[str, str]], bytes]:
        c = http.client.HTTPConnection(self.target, timeout=60)
        headers = {k: v for k, v in h.headers.items() if k.lower() not in ("connection", "accept-encoding")}
        c.request(h.command, h.path, body or None, headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, r.getheaders(), data
