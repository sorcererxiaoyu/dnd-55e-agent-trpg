#!/usr/bin/env python3
"""Read-only local tactical & HUD board server (127.0.0.1 only, physically isolates state/dm_secret/)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from lib.paths import ASSETS_DIR, CODEX_DIR, LOGS_DIR, PUBLIC_STATE_DIR, WEB_DIR, read_json, read_text

ALLOWED_ASSET_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}


def _safe_under(base: Path, rel_path: str) -> Path | None:
    """Resolve rel_path strictly inside base directory; block traversal & any dm_secret reference."""
    norm = unquote(rel_path).replace("\\", "/").lstrip("/")
    if not norm or ".." in norm.split("/") or "dm_secret" in norm.lower():
        return None
    try:
        candidate = (base / norm).resolve()
        candidate.relative_to(base.resolve())
        return candidate
    except Exception:
        return None


class TacticalBoardHandler(BaseHTTPRequestHandler):
    server_version = "DnD55eBoard/1.0"

    def log_message(self, format: str, *args: object) -> None:
        # Keep terminal quiet unless running in verbose mode.
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        # Hard physical firewall: block any secret path immediately.
        lower_path = path.lower()
        if "dm_secret" in lower_path or ".." in path or "oracle_log" in lower_path or "death_saves" in lower_path:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "403 Forbidden: DM secret state is physically isolated."})
            return

        if path in ("/", "/index.html"):
            index_file = WEB_DIR / "index.html"
            if not index_file.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "web/index.html not found"})
                return
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", index_file.read_bytes())
            return

        if path == "/api/state":
            party_pub = read_json(PUBLIC_STATE_DIR / "party_public.json", {"members": [], "time_header": ""})
            combat_pub = read_json(PUBLIC_STATE_DIR / "combat.json", {"active": False, "units": [], "grid": {"width": 12, "height": 12, "cells": []}, "log": []})
            combat_log_raw = read_text(LOGS_DIR / "combat_log.md", "")
            log_lines = [ln for ln in combat_log_raw.splitlines() if ln.strip()][-60:]

            codex_files: list[str] = []
            if CODEX_DIR.exists():
                for p in sorted(CODEX_DIR.rglob("*.md")):
                    codex_files.append(str(p.relative_to(CODEX_DIR)).replace("\\", "/"))

            self._send_json(
                HTTPStatus.OK,
                {
                    "party": party_pub,
                    "combat": combat_pub,
                    "combat_log_tail": log_lines,
                    "codex_files": codex_files,
                },
            )
            return

        if path == "/api/codex":
            qs = parse_qs(parsed.query)
            rel = (qs.get("file") or [""])[0]
            target = _safe_under(CODEX_DIR, rel)
            if target is None or not target.is_file() or target.suffix.lower() != ".md":
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid or forbidden codex file"})
                return
            self._send_json(HTTPStatus.OK, {"file": rel, "content": read_text(target)})
            return

        if path.startswith("/assets/"):
            rel = path[len("/assets/") :]
            target = _safe_under(ASSETS_DIR, rel)
            if target is None or not target.is_file() or target.suffix.lower() not in ALLOWED_ASSET_EXTS:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid or forbidden asset"})
                return
            ctype, _ = mimetypes.guess_type(str(target))
            self._send_bytes(HTTPStatus.OK, ctype or "application/octet-stream", target.read_bytes())
            return

        self._send_json(HTTPStatus.FORBIDDEN, {"error": "Endpoint not allowed on read-only public board server."})


def create_server(host: str = "127.0.0.1", port: int = 8765, verbose: bool = False) -> ThreadingHTTPServer:
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("Security rule: board_server.py may only bind to 127.0.0.1 / localhost.")
    srv = ThreadingHTTPServer((host, port), TacticalBoardHandler)
    srv.verbose = verbose  # type: ignore[attr-defined]
    return srv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D&D 5.5e 本機唯讀即時戰術與狀態面板伺服器（僅監聽 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    srv = create_server("127.0.0.1", args.port, verbose=args.verbose)
    print(f"[Tactical Board] Running read-only HUD at http://127.0.0.1:{args.port}/ (state/dm_secret/ isolated)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[Tactical Board] Stopped.")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
