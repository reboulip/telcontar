"""Serve one built view as a local page, with the HTTP side of the view adapter.

A stand-in for the daemon's HTTP API: 127.0.0.1 only, random port, session token, Host and
Origin checks. The plan comes from the POC-2 fixture; decisions are kept in memory.
"""

import argparse
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

FIXTURE = Path(__file__).resolve().parent.parent / "mcp-sdk-v2" / "fixtures" / "plan.json"
# One inline file; no eval, no external origin.
CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'"
)


class LocalView(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, view: Path, port: int = 0):
        super().__init__(("127.0.0.1", port), Handler)
        self.html = view.read_bytes()
        self.token = secrets.token_urlsafe(24)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.plan = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.plan |= {"state": "previewed", "confirm_token": secrets.token_hex(8)}
        self.excluded: list[str] = []

    @property
    def url(self) -> str:
        return f"{self.origin}/?plan={self.plan['plan_id']}&t={self.token}"


class Handler(BaseHTTPRequestHandler):
    server: LocalView

    def log_message(self, format: str, *args: object) -> None:
        pass  # the request line holds the token

    def send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def reply(self, status: int, data: dict) -> None:
        self.send(status, json.dumps(data).encode("utf-8"), "application/json")

    def refuse(self, status: int, code: str, message: str) -> None:
        self.reply(status, {"code": code, "message": message})

    def allowed(self) -> bool:
        # Host stops DNS rebinding; Origin stops other web pages.
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self.refuse(403, "forbidden_host", "Unexpected Host header.")
        elif self.headers.get("Origin") not in (None, self.server.origin):
            self.refuse(403, "forbidden_origin", "Foreign origin.")
        else:
            given = parse_qs(urlsplit(self.path).query).get("t", [""])[0]
            if secrets.compare_digest(given.encode(), self.server.token.encode()):
                return True
            self.refuse(403, "bad_token", "Missing or wrong session token.")
        return False

    def do_GET(self) -> None:
        if not self.allowed():
            return
        path = urlsplit(self.path).path
        if path == "/":
            self.send(200, self.server.html, "text/html; charset=utf-8")
        elif path == f"/api/plan/{self.server.plan['plan_id']}":
            self.reply(200, self.server.plan)
        else:
            self.refuse(404, "not_found", "Unknown path.")

    def do_POST(self) -> None:
        if not self.allowed():
            return
        plan = self.server.plan
        if urlsplit(self.path).path != f"/api/plan/{plan['plan_id']}/decision":
            return self.refuse(404, "not_found", "Unknown path.")
        if self.headers.get("Origin") != self.server.origin:
            return self.refuse(403, "forbidden_origin", "A write needs this page's origin.")
        if self.headers.get_content_type() != "application/json":
            return self.refuse(415, "bad_request", "JSON only.")
        length = min(int(self.headers.get("Content-Length") or 0), 65536)
        try:
            body = json.loads(self.rfile.read(length))
            decision, given = body["decision"], str(body["confirm_token"])
            excluded = [str(op) for op in body.get("excluded_op_ids", [])]
        except (ValueError, KeyError, TypeError):
            return self.refuse(400, "bad_request", "Invalid body.")
        if decision not in ("approve", "reject"):
            return self.refuse(400, "bad_request", "Unknown decision.")
        if not secrets.compare_digest(given.encode(), plan["confirm_token"].encode()):
            return self.refuse(409, "approval_required", "Wrong confirm_token.")
        plan["state"] = "approved" if decision == "approve" else "rejected"
        self.server.excluded = excluded
        self.reply(
            200,
            {"plan_id": plan["plan_id"], "state": plan["state"], "excluded_op_ids": excluded},
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", type=Path, help="built HTML file")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    server = LocalView(args.view, args.port)
    print(server.url, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
