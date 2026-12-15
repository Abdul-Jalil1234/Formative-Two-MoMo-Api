"""XML -> JSON parsing for the MoMo SMS dataset.

Each <sms .../> element carries raw attributes (address, date, body, ...).
The business fields (type, amount, sender, receiver, fee, balance, tx id,
timestamp) live inside the free-text ``body`` so we extract them with regexes.
Records that match no known pattern are kept with transaction_type="other"
so no data is ever silently dropped.
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

NUM = r"([\d,]+(?:\.\d+)?)"
NAME = r"([A-Za-z][A-Za-z0-9 .'&\-]*?)"
KIGALI = timezone(timedelta(hours=2))  # MTN Rwanda local time (CAT)

RE_BALANCE = re.compile(r"new balance\s*:?\s*" + NUM, re.I)
RE_FEE = re.compile(r"Fee (?:was|paid)\s*:?\s*" + NUM, re.I)
RE_TXID = re.compile(r"(?:Financial Transaction Id|TxId)\s*:?\s*(\d+)", re.I)
RE_TS = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
RE_AGENT = re.compile(r"agent:?\s+(.+?)\s*\(", re.I)
RE_AMOUNT = re.compile(NUM + r"\s*RWF", re.I)

# (type, regex, sender-group-or-literal, receiver-group-or-literal)
# First match wins, so the most specific patterns come first.
RULES = [
    ("otp", re.compile(r"one-time password", re.I), None, None),
    ("airtime", re.compile(rf"payment of {NUM} RWF to Airtime", re.I), "You", "Airtime"),
    ("cash_power", re.compile(rf"payment of {NUM} RWF to MTN Cash Power", re.I), "You", "MTN Cash Power"),
    ("bundle", re.compile(rf"payment of {NUM} RWF to Bundles and Packs", re.I), "You", "Bundles and Packs"),
    ("bundle", re.compile(rf"transaction of {NUM} RWF by Data Bundle", re.I), "You", "Data Bundle MTN"),
    ("bundle", re.compile(rf"Yello!Umaze kugura .*? igura {NUM} RWF", re.I), "You", "MTN Bundles"),
    ("third_party_debit", re.compile(rf"transaction of {NUM} RWF by {NAME} on your MOMO", re.I), "You", 2),
    ("third_party_debit", re.compile(rf"transaction with amount {NUM} RWF for {NAME}[ .,]", re.I), "You", 2),
    ("third_party_debit", re.compile(rf"payment of {NUM} RWF to {NAME} with token", re.I), "You", 2),
    ("payment", re.compile(rf"Your payment of {NUM} RWF to {NAME} \(?\d+\)? ", re.I), "You", 2),
    ("reversal", re.compile(rf"transaction to {NAME} \(\d+\) with {NUM} RWF", re.I), "Reversal", 1),
    ("transfer", re.compile(rf"{NUM} RWF transferred to {NAME} \(", re.I), "You", 2),
    ("transfer", re.compile(rf"You have transferred {NUM} RWF to {NAME} \(", re.I), "You", 2),
    ("received", re.compile(rf"You have received {NUM} RWF from {NAME} \(", re.I), 2, "You"),
    ("deposit", re.compile(rf"deposit of {NUM} RWF", re.I), "Bank / Cash agent", "You"),
    ("deposit", re.compile(rf"DEPOSIT RWF {NUM} Receiver", re.I), "Bank / Cash agent", "You"),
    ("withdrawal", re.compile(rf"withdrawn {NUM} RWF", re.I), "You", "AGENT"),
]


def _num(s):
    return float(s.replace(",", "")) if s else None


def normalise(body: str) -> str:
    """Collapse whitespace and repair line-wrap damage such as '2024- 05-12'."""
    body = re.sub(r"\s+", " ", body).strip()
    return re.sub(r"(?<=\d)-\s+(?=\d)", "-", body)


def parse_body(body: str) -> dict:
    body = normalise(body)
    out = {"transaction_type": "other", "amount": None, "sender": None,
           "receiver": None, "fee": None, "balance": None,
           "financial_transaction_id": None, "timestamp": None}
    for ttype, rx, snd, rcv in RULES:
        m = rx.search(body)
        if not m:
            continue
        out["transaction_type"] = ttype
        out["amount"] = _num(m.group(2 if ttype == "reversal" else 1)) if ttype != "otp" else None

        def pick(spec):
            if spec == "AGENT":
                a = RE_AGENT.search(body)
                return a.group(1).strip() if a else "Agent"
            return m.group(spec).strip() if isinstance(spec, int) else spec
        out["sender"], out["receiver"] = pick(snd), pick(rcv)
        break
    else:  # unknown shape: still try to salvage an amount
        if (m := RE_AMOUNT.search(body)):
            out["amount"] = _num(m.group(1))
    if (m := RE_BALANCE.search(body)): out["balance"] = _num(m.group(1))
    if (m := RE_FEE.search(body)): out["fee"] = _num(m.group(1))
    if (m := RE_TXID.search(body)): out["financial_transaction_id"] = m.group(1)
    if (m := RE_TS.search(body)): out["timestamp"] = m.group(1)
    if out["fee"] is None and out["amount"] is not None:
        out["fee"] = 0.0  # SMS states no fee -> none charged
    return out


def _epoch_ms_to_iso(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=KIGALI).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


PAGE_NOISE = re.compile(r"^\s*Page\s*\n\s*\d+\s*\n\s*of\s+\d+\s*$", re.M)


def load_root(path):
    """Read the XML defensively.

    Exports copied out of a PDF/Canvas viewer can carry a "Page 1 of 198"
    preamble (or repeated page footers) that make the file invalid XML, so we
    drop anything before the XML declaration / root tag and any page markers.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    start = min((i for i in (text.find("<?xml"), text.find("<smses")) if i != -1), default=0)
    text = PAGE_NOISE.sub("", text[start:])
    text = re.sub(r"^<\?xml[^>]*\?>\s*", "", text)  # ET.fromstring rejects str+encoding decl
    return ET.fromstring(text)


def parse_xml(path) -> list[dict]:
    """Parse the SMS XML into a list of JSON-serialisable dicts with int ids."""
    root = load_root(path)
    records = []
    for i, sms in enumerate(root.iter("sms"), start=1):
        body = sms.get("body", "") or ""
        rec = {"id": i}
        rec.update(parse_body(body))
        # fall back to the SMS envelope timestamp when the body has none
        rec["timestamp"] = rec["timestamp"] or _epoch_ms_to_iso(sms.get("date"))
        rec["address"] = sms.get("address")
        rec["readable_date"] = sms.get("readable_date")
        rec["body"] = normalise(body)
        records.append(rec)
    return records


def save_json(records, path):
    Path(path).write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "data/modified_sms_v2.xml"
    dst = sys.argv[2] if len(sys.argv) > 2 else "data/transactions.json"
    recs = parse_xml(src)
    save_json(recs, dst)
    other = sum(r["transaction_type"] == "other" for r in recs)
    print(f"Parsed {len(recs)} records -> {dst} ({other} unclassified)")
