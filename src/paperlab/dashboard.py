from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from .config import AppContext
from .health import cycle_health, model_health
from .ledger import Ledger
from .report import build_report


class DashboardHandler(BaseHTTPRequestHandler):
    ctx: AppContext

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _ledger_payload(self) -> tuple[Ledger, dict[str, Any], dict[str, Any], str]:
        ledger = Ledger(self.ctx)
        health = cycle_health(ledger.last_cycle())
        sleeves = ledger.sleeve_rows()
        metrics, html = build_report(
            ledger.all_bets(),
            self.ctx,
            "multi-sport",
            bankroll=ledger.current_bankroll(),
            health=health,
            sleeve_rows=sleeves,
            starting_bankroll=sum(float(row["starting"]) for row in sleeves),
            predictions=ledger.all_predictions(),
        )
        return ledger, health, metrics, html

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if path == "/health":
            with Ledger(self.ctx) as ledger:
                health = cycle_health(ledger.last_cycle())
                payload = {
                    "ok": True,
                    "health": health,
                    "model_health": model_health(self.ctx),
                    "bankroll": round(ledger.current_bankroll(), 2),
                    "open_bets": len(ledger.open_bets()),
                    "prediction_coverage": ledger.prediction_coverage(),
                }
            self._json(payload)
            return
        if path == "/api/summary":
            ledger, health, metrics, _ = self._ledger_payload()
            try:
                payload = {
                    "ok": True,
                    "health": health,
                    "model_health": model_health(self.ctx),
                    "metrics": metrics,
                    "sleeves": ledger.sleeve_rows(),
                    "open_bets": [dict(row) for row in ledger.open_bets()],
                    "last_cycle": ledger.last_cycle(),
                }
            finally:
                ledger.close()
            self._json(payload)
            return
        if path == "/report":
            report_path = self.ctx.reports_dir / "latest.html"
            if report_path.exists():
                self._send(
                    200,
                    report_path.read_bytes(),
                    "text/html; charset=utf-8",
                )
                return
        if path in {"/", "/index.html"}:
            ledger, _, _, html = self._ledger_payload()
            ledger.close()
            html = html.replace(
                "</head>",
                '<meta http-equiv="refresh" content="60"></head>',
                1,
            )
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve_dashboard(ctx: AppContext, host: str = "127.0.0.1", port: int = 8765) -> None:
    handler = type("BoundDashboardHandler", (DashboardHandler,), {"ctx": ctx})
    server = DashboardServer((host, port), handler)
    print(f"Dashboard: http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
