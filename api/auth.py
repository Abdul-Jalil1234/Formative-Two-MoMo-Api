"""HTTP Basic authentication with a few hardening measures.

* credentials come from the environment (never hard-coded in the handler)
* only a salted PBKDF2 hash of the password is kept in memory
* comparisons use hmac.compare_digest (constant time)
* the hash is always computed, so response time does not reveal whether the
  username exists
* repeated failures from one client are throttled (HTTP 429)
"""
import base64
import binascii
import hashlib
import hmac
import os
import threading
import time
from collections import defaultdict, deque

ITERATIONS = 200_000


class BasicAuthenticator:
    def __init__(self, username, password, max_failures=5, window=60):
        self._user = username.encode()
        self._salt = os.urandom(16)
        self._hash = self._derive(password)
        self.max_failures, self.window = max_failures, window
        self._fails = defaultdict(deque)
        self._lock = threading.Lock()

    def _derive(self, password):
        return hashlib.pbkdf2_hmac("sha256", password.encode(), self._salt, ITERATIONS)

    @staticmethod
    def parse_header(header):
        """Return (username, password) bytes/str or None if malformed."""
        if not header or not header.lower().startswith("basic "):
            return None
        try:
            raw = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return None
        user, sep, pwd = raw.partition(":")
        return (user, pwd) if sep else None

    def retry_after(self, client):
        """Seconds the client must wait, or 0 if it may try."""
        now = time.monotonic()
        with self._lock:
            q = self._fails[client]
            while q and now - q[0] > self.window:
                q.popleft()
            return int(self.window - (now - q[0])) + 1 if len(q) >= self.max_failures else 0

    def check(self, header, client="-"):
        creds = self.parse_header(header)
        user, pwd = creds if creds else ("", "")
        ok_hash = hmac.compare_digest(self._derive(pwd), self._hash)
        ok_user = hmac.compare_digest(user.encode(), self._user)
        ok = bool(creds) and ok_hash and ok_user
        with self._lock:
            if ok:
                self._fails.pop(client, None)
            elif header:  # a bare request with no credentials is just the normal challenge probe
                self._fails[client].append(time.monotonic())
        return ok
