from __future__ import annotations

import json
from datetime import datetime
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from paper_trading.persistence import PersistenceLayer
from paper_trading.time_utils import now_kst


class StableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class OpsDashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory: str | None = None, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            self._send_json({"ok": False, "error": "invalid_json"}, status=HTTPStatus.BAD_REQUEST)
            return

        if self.path == "/api/trading-mode":
            mode = str(payload.get("mode", "")).strip().lower()
            if mode not in {"intraday", "scalping"}:
                self._send_json({"ok": False, "error": "invalid_mode"}, status=HTTPStatus.BAD_REQUEST)
                return

            persistence = PersistenceLayer("output")
            actions = persistence.load_manual_actions()
            actions = [
                item for item in actions
                if not (
                    item.get("status") == "pending"
                    and item.get("type") == "mode_switch"
                    and str(item.get("mode", "")).strip().lower() == mode
                )
            ]
            actions.append(
                {
                    "id": f"mode-{mode}-{datetime.now().strftime('%Y%m%d%H%M%S%f')}",
                    "timestamp": now_kst().isoformat(),
                    "type": "mode_switch",
                    "mode": mode,
                    "status": "pending",
                }
            )
            persistence.save_manual_actions(actions)
            self._send_json({"ok": True, "mode": mode, "status": "pending"})
            return

        if self.path != "/api/manual-close":
            self.send_error(HTTPStatus.NOT_FOUND, "unknown_endpoint")
            return

        symbol = str(payload.get("symbol", "")).strip().upper()
        if not symbol:
            self._send_json({"ok": False, "error": "missing_symbol"}, status=HTTPStatus.BAD_REQUEST)
            return

        persistence = PersistenceLayer("output")
        actions = persistence.load_manual_actions()
        actions = [
            item for item in actions
            if not (
                item.get("status") == "pending"
                and item.get("type") == "manual_close"
                and str(item.get("symbol", "")).strip().upper() == symbol
            )
        ]
        actions.append(
            {
                "id": f"{symbol}-{datetime.now().strftime('%Y%m%d%H%M%S%f')}",
                "timestamp": now_kst().isoformat(),
                "type": "manual_close",
                "symbol": symbol,
                "status": "pending",
            }
        )
        persistence.save_manual_actions(actions)
        self._send_json({"ok": True, "symbol": symbol, "status": "pending"})

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def _send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    directory = str(Path("C:/bit"))
    handler = partial(OpsDashboardHandler, directory=directory)
    server = StableThreadingHTTPServer(("0.0.0.0", 8000), handler)
    print("dashboard_server_running:http://localhost:8000/dashboard/index.html")
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
