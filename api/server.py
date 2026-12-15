"""MoMo SMS Transactions REST API - plain Python (http.server), no dependencies.

Run:  python3 -m api.server [--host 127.0.0.1] [--port 8000] [--data data/transactions.json]
Auth: HTTP Basic. Set MOMO_API_USER / MOMO_API_PASSWORD (defaults: admin / momo-secret).
"""
import argparse
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.auth import BasicAuthenticator  # noqa: E402
from api.store import STRATEGIES, TYPES, TransactionStore, ValidationError  # noqa: E402
from dsa.parser import parse_xml  # noqa: E402

MAX_BODY = 64 * 1024
RE_ITEM = re.compile(r"^/transactions/([^/]+)/?$")
RE_COLL = re.compile(r"^/transactions/?$")
STATUS_TEXT = {200: "OK", 201: "Created", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found",
               405: "Method Not Allowed", 413: "Payload Too Large", 415: "Unsupported Media Type",
               422: "Unprocessable Entity", 429: "Too Many Requests", 500: "Internal Server Error"}


class ApiError(Exception):
    def __init__(self, status, message, details=None, headers=None):
        self.status, self.message, self.details, self.headers = status, message, details, headers or {}


class Handler(BaseHTTPRequestHandler):
    server_version = "MoMoAPI/1.0"
    sys_version = ""
    store: TransactionStore
    auth: BasicAuthenticator

    # ---- plumbing ----------------------------------------------------
    def log_message(self, fmt, *args):  # never logs the Authorization header
        sys.stderr.write("%s - [%s] %s\n" % (self.client_address[0], self.log_date_time_string(), fmt % args))

    def _send(self, status, payload=None, headers=None):
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, e: ApiError):
        err = {"code": e.status, "status": STATUS_TEXT.get(e.status, "Error"), "message": e.message}
        if e.details:
            err["details"] = e.details
        self._send(e.status, {"error": err}, e.headers)

    def _read_json(self):
        if "application/json" not in (self.headers.get("Content-Type") or "").lower():
            raise ApiError(415, "Content-Type must be application/json")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "Invalid Content-Length header")
        if length <= 0:
            raise ApiError(400, "Request body is required")
        if length > MAX_BODY:
            raise ApiError(413, f"Body exceeds {MAX_BODY} bytes")
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, f"Malformed JSON: {exc}")

    def _authenticate(self):
        client = self.client_address[0]
        wait = self.auth.retry_after(client)
        if wait:
            raise ApiError(429, "Too many failed login attempts", headers={"Retry-After": str(wait)})
        if not self.auth.check(self.headers.get("Authorization"), client):
            raise ApiError(401, "Invalid or missing credentials",
                           headers={"WWW-Authenticate": 'Basic realm="MoMo API", charset="UTF-8"'})

    @staticmethod
    def _int_id(raw):
        if not raw.isdigit():
            raise ApiError(400, f"Transaction id must be a positive integer, got '{raw}'")
        return int(raw)

    # ---- dispatch ----------------------------------------------------
    def _route(self):
        url = urlparse(self.path)
        path, qs = url.path, parse_qs(url.query)
        if path == "/health":
            if self.command not in ("GET", "HEAD"):
                raise ApiError(405, "Method not allowed", headers={"Allow": "GET, HEAD"})
            return 200, {"status": "ok", "records": len(self.store)}, {}
        self._authenticate()  # everything below needs valid credentials
        m = RE_ITEM.match(path)
        if path == "/stats":
            if self.command != "GET":
                raise ApiError(405, "Method not allowed", headers={"Allow": "GET"})
            return 200, self.store.stats(), {}
        if RE_COLL.match(path):
            if self.command == "GET":
                return self._list(qs)
            if self.command == "POST":
                rec = self._guard(lambda: self.store.create(self._read_json()))
                return 201, rec, {"Location": f"/transactions/{rec['id']}"}
            raise ApiError(405, "Method not allowed", headers={"Allow": "GET, POST"})
        if m:
            tx_id = self._int_id(m.group(1))
            if self.command == "GET":
                strategy = (qs.get("strategy", ["dict"])[0]).lower()
                if strategy not in STRATEGIES:
                    raise ApiError(400, f"strategy must be one of {list(STRATEGIES)}")
                rec, ns = self.store.get(tx_id, strategy)
                if rec is None:
                    raise ApiError(404, f"Transaction {tx_id} not found")
                return 200, rec, {"X-Lookup-Strategy": strategy, "X-Lookup-Time-Ns": str(ns)}
            if self.command in ("PUT", "PATCH"):
                payload = self._read_json()
                op = self.store.replace if self.command == "PUT" else self.store.patch
                rec = self._guard(lambda: op(tx_id, payload))
                if rec is None:
                    raise ApiError(404, f"Transaction {tx_id} not found")
                return 200, rec, {}
            if self.command == "DELETE":
                if self.store.delete(tx_id) is None:
                    raise ApiError(404, f"Transaction {tx_id} not found")
                return 200, {"message": f"Transaction {tx_id} deleted", "id": tx_id}, {}
            raise ApiError(405, "Method not allowed", headers={"Allow": "GET, PUT, PATCH, DELETE"})
        raise ApiError(404, f"No such resource: {path}")

    @staticmethod
    def _guard(fn):
        try:
            return fn()
        except ValidationError as ve:
            raise ApiError(422, "Validation failed", ve.details)

    def _list(self, qs):
        def one(name, default=None):
            return qs.get(name, [default])[0]

        def num(name, cast):
            v = one(name)
            if v is None:
                return None
            try:
                n = cast(v)
            except ValueError:
                raise ApiError(400, f"Query parameter '{name}' must be a number")
            if n < 0:
                raise ApiError(400, f"Query parameter '{name}' must not be negative")
            return n
        type_ = one("type")
        if type_ and type_ not in TYPES:
            raise ApiError(400, f"type must be one of {sorted(TYPES)}")
        sort = one("sort", "id")
        if sort.lstrip("-") not in ("id", "amount", "timestamp", "fee", "balance"):
            raise ApiError(400, "sort must be one of id, amount, timestamp, fee, balance (prefix '-' for descending)")
        limit = num("limit", int)
        if limit is not None and not 1 <= limit <= 5000:
            raise ApiError(400, "limit must be between 1 and 5000")
        offset = num("offset", int) or 0
        rows, total = self.store.list(type_, one("q"), num("min_amount", float), num("max_amount", float),
                                      one("date_from"), one("date_to"), sort, limit, offset)
        return 200, {"total": total, "count": len(rows), "offset": offset, "limit": limit, "data": rows}, {}

    def _handle(self):
        t0 = time.perf_counter()
        try:
            status, payload, headers = self._route()
            self._send(status, payload, headers)
        except ApiError as e:
            self._error(e)
        except Exception as exc:  # last-resort guard: never leak a traceback to the client
            sys.stderr.write(f"Unhandled error: {exc!r}\n")
            self._error(ApiError(500, "Internal server error"))
        finally:
            self.log_message('"%s" %.1fms', self.requestline, (time.perf_counter() - t0) * 1000)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _handle


def load_records(data_path: Path):
    if data_path.exists():
        return json.loads(data_path.read_text(encoding="utf-8"))
    xml = data_path.with_name("modified_sms_v2.xml")
    print(f"{data_path} not found - parsing {xml}")
    return parse_xml(xml)


def make_server(host, port, records, user, password, max_failures=5):
    bound = type("BoundHandler", (Handler,), {"store": TransactionStore(records),
                                              "auth": BasicAuthenticator(user, password, max_failures)})
    return ThreadingHTTPServer((host, port), bound)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "transactions.json")
    a = ap.parse_args()
    user = os.environ.get("MOMO_API_USER", "admin")
    pwd = os.environ.get("MOMO_API_PASSWORD", "momo-secret")
    if "MOMO_API_PASSWORD" not in os.environ:
        print("WARNING: using the default demo password - set MOMO_API_USER / MOMO_API_PASSWORD for anything real.")
    srv = make_server(a.host, a.port, load_records(a.data), user, pwd)
    print(f"MoMo API serving {len(srv.RequestHandlerClass.store)} transactions on http://{a.host}:{a.port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        srv.server_close()


if __name__ == "__main__":
    main()
