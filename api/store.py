"""Thread-safe in-memory transaction store.

Two views of the same data are kept in sync:
  * ``_list`` / ``_ids``  - records ordered by id (used by linear and binary search)
  * ``_index``            - dict id -> record (O(1) lookups, the default strategy)
"""
import threading
import time
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from dsa.search import binary_search, dict_lookup, linear_search

TYPES = {"received", "deposit", "withdrawal", "transfer", "payment", "airtime",
         "cash_power", "bundle", "third_party_debit", "reversal", "otp", "other"}
WRITABLE = {"transaction_type", "amount", "sender", "receiver", "fee", "balance",
            "financial_transaction_id", "timestamp", "address", "readable_date", "body"}
REQUIRED = ("transaction_type", "amount", "sender", "receiver")
KIGALI = timezone(timedelta(hours=2))
STRATEGIES = ("dict", "linear", "binary")


class ValidationError(Exception):
    def __init__(self, details):
        super().__init__("validation failed")
        self.details = details


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(payload, partial=False):
    """Return a cleaned dict or raise ValidationError listing every problem."""
    if not isinstance(payload, dict):
        raise ValidationError(["body must be a JSON object"])
    errs = []
    unknown = sorted(set(payload) - WRITABLE)
    if unknown:
        errs.append(f"unknown or read-only field(s): {', '.join(unknown)}")
    if not partial:
        errs += [f"'{f}' is required" for f in REQUIRED if f not in payload]
    data = {k: v for k, v in payload.items() if k in WRITABLE}
    if "transaction_type" in data and data["transaction_type"] not in TYPES:
        errs.append(f"'transaction_type' must be one of {sorted(TYPES)}")
    for f in ("amount", "fee", "balance"):
        if f in data and data[f] is not None and (not _is_num(data[f]) or data[f] < 0):
            errs.append(f"'{f}' must be a non-negative number")
    if "amount" in data and data["amount"] is None and data.get("transaction_type") != "otp":
        errs.append("'amount' may only be null for transaction_type 'otp'")
    for f in ("sender", "receiver"):
        if f in data and data[f] is not None and (not isinstance(data[f], str) or not data[f].strip()):
            errs.append(f"'{f}' must be a non-empty string")
    for f in ("financial_transaction_id", "address", "readable_date", "body"):
        if f in data and data[f] is not None and not isinstance(data[f], str):
            errs.append(f"'{f}' must be a string")
    if "timestamp" in data:
        try:
            datetime.strptime(str(data["timestamp"]), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            errs.append("'timestamp' must look like 'YYYY-MM-DD HH:MM:SS'")
    if errs:
        raise ValidationError(errs)
    return data


class TransactionStore:
    def __init__(self, records):
        self._lock = threading.RLock()
        self._list = sorted(records, key=lambda r: r["id"])
        self._ids = [r["id"] for r in self._list]
        self._index = {r["id"]: r for r in self._list}
        self._next_id = (self._ids[-1] + 1) if self._ids else 1

    def __len__(self):
        return len(self._list)

    # ---- reads -----------------------------------------------------------
    def get(self, tx_id, strategy="dict"):
        """Return (record|None, elapsed_ns) using the requested search strategy."""
        with self._lock:
            t0 = time.perf_counter_ns()
            if strategy == "linear":
                rec = linear_search(self._list, tx_id)
            elif strategy == "binary":
                rec = binary_search(self._list, self._ids, tx_id)
            else:
                rec = dict_lookup(self._index, tx_id)
            elapsed = time.perf_counter_ns() - t0
            return (dict(rec) if rec else None), elapsed

    def list(self, type_=None, q=None, min_amount=None, max_amount=None,
             date_from=None, date_to=None, sort="id", limit=None, offset=0):
        with self._lock:
            rows = self._list
            if type_:
                rows = [r for r in rows if r["transaction_type"] == type_]
            if q:
                ql = q.lower()
                rows = [r for r in rows if ql in (r.get("sender") or "").lower()
                        or ql in (r.get("receiver") or "").lower() or ql in (r.get("body") or "").lower()]
            if min_amount is not None:
                rows = [r for r in rows if r["amount"] is not None and r["amount"] >= min_amount]
            if max_amount is not None:
                rows = [r for r in rows if r["amount"] is not None and r["amount"] <= max_amount]
            if date_from:
                rows = [r for r in rows if (r["timestamp"] or "") >= date_from]
            if date_to:
                rows = [r for r in rows if (r["timestamp"] or "") <= date_to + " 23:59:59"]
            desc = sort.startswith("-")
            key = sort.lstrip("-")
            if key != "id" or desc:  # None values always sort last, in either direction
                present = sorted((r for r in rows if r.get(key) is not None), key=lambda r: r[key], reverse=desc)
                rows = present + [r for r in rows if r.get(key) is None]
            total = len(rows)
            page = rows[offset: offset + limit] if limit is not None else rows[offset:]
            return [dict(r) for r in page], total

    def stats(self):
        with self._lock:
            by_type = defaultdict(lambda: {"count": 0, "total_amount": 0.0, "total_fees": 0.0})
            for r in self._list:
                s = by_type[r["transaction_type"]]
                s["count"] += 1
                s["total_amount"] += r["amount"] or 0
                s["total_fees"] += r["fee"] or 0
            stamps = [r["timestamp"] for r in self._list if r["timestamp"]]
            return {"total_transactions": len(self._list),
                    "first_transaction": min(stamps) if stamps else None,
                    "last_transaction": max(stamps) if stamps else None,
                    "by_type": {k: {**v, "total_amount": round(v["total_amount"], 2),
                                    "total_fees": round(v["total_fees"], 2)} for k, v in sorted(by_type.items())}}

    # ---- writes ----------------------------------------------------------
    @staticmethod
    def _complete(data):
        now = datetime.now(KIGALI)
        rec = {"transaction_type": None, "amount": None, "sender": None, "receiver": None,
               "fee": 0.0, "balance": None, "financial_transaction_id": None,
               "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"), "address": "API",
               "readable_date": None, "body": None}
        rec.update(data)
        return rec

    def create(self, payload):
        data = validate(payload)
        with self._lock:
            rec = {"id": self._next_id, **self._complete(data)}
            self._next_id += 1
            self._list.append(rec)       # ids are monotonic so the list stays sorted
            self._ids.append(rec["id"])
            self._index[rec["id"]] = rec
            return dict(rec)

    def replace(self, tx_id, payload):
        """PUT: full replacement (all required fields must be present)."""
        data = validate(payload)
        with self._lock:
            old = self._index.get(tx_id)
            if old is None:
                return None
            old.clear()
            old.update({"id": tx_id, **self._complete(data)})
            return dict(old)

    def patch(self, tx_id, payload):
        """PATCH: partial update (bonus endpoint)."""
        data = validate(payload, partial=True)
        with self._lock:
            old = self._index.get(tx_id)
            if old is None:
                return None
            merged = {**old, **data}
            validate({k: v for k, v in merged.items() if k != "id"})  # re-check final state
            old.update(data)
            return dict(old)

    def delete(self, tx_id):
        with self._lock:
            rec = self._index.pop(tx_id, None)
            if rec is None:
                return None
            i = bisect_left(self._ids, tx_id)
            del self._ids[i]
            del self._list[i]
            return rec
