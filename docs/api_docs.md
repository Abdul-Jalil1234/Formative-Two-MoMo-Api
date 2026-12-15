# MoMo Transactions API – Documentation

Base URL (local): `http://127.0.0.1:8000`
Format: JSON (`Content-Type: application/json; charset=utf-8`) · Auth: HTTP Basic on every endpoint except `/health`.

```bash
export B=http://127.0.0.1:8000
export AUTH='admin:momo-secret'      # override with MOMO_API_USER / MOMO_API_PASSWORD
```

## Transaction object

| Field | Type | Notes |
|---|---|---|
| `id` | integer | Server-assigned, never reused, read-only |
| `transaction_type` | string | `received`, `deposit`, `withdrawal`, `transfer`, `payment`, `airtime`, `cash_power`, `bundle`, `third_party_debit`, `reversal`, `otp`, `other` |
| `amount` | number \| null | RWF, ≥ 0 (null only for `otp`) |
| `sender` / `receiver` | string \| null | Counter-party name; the account owner is `"You"` |
| `fee` | number | RWF, defaults to `0` |
| `balance` | number \| null | Balance after the transaction, when the SMS states it |
| `financial_transaction_id` | string \| null | MTN transaction id (`TxId`) |
| `timestamp` | string | `YYYY-MM-DD HH:MM:SS` (Rwanda time) |
| `address`, `readable_date`, `body` | string \| null | Raw SMS envelope fields |

## Quick reference

| Method | Path | Purpose | Success |
|---|---|---|---|
| GET | `/transactions` | List (filter, sort, paginate) | 200 |
| GET | `/transactions/{id}` | One transaction | 200 |
| POST | `/transactions` | Create | 201 |
| PUT | `/transactions/{id}` | Replace (full body) | 200 |
| PATCH | `/transactions/{id}` | Partial update | 200 |
| DELETE | `/transactions/{id}` | Delete | 200 |
| GET | `/stats` | Totals per type | 200 |
| GET | `/health` | Liveness, no auth | 200 |

---

## 1. GET /transactions – list all

Query parameters (all optional): `type`, `q` (case-insensitive search in sender/receiver/body), `min_amount`, `max_amount`, `date_from`, `date_to` (`YYYY-MM-DD`), `sort` (`id`, `amount`, `timestamp`, `fee`, `balance`; prefix `-` for descending), `limit` (1–5000), `offset`. With no `limit`, **all** matching records are returned.

**Request**
```bash
curl -u $AUTH "$B/transactions?type=deposit&sort=-amount&limit=2"
```
**Response – 200 OK**
```json
{
  "total": 249,
  "count": 2,
  "offset": 0,
  "limit": 2,
  "data": [
    {"id": 956, "transaction_type": "deposit", "amount": 1050000.0, "sender": "Bank / Cash agent", "receiver": "You", "fee": 0.0, "balance": 1064480.0, "financial_transaction_id": null, "timestamp": "2024-09-24 10:41:07", "address": "M-Money", "readable_date": "24 Sep 2024 10:41:13 AM", "body": "*113*R*A bank deposit of 1050000 RWF has been ad ..."},
    {"...": "second record omitted"}
  ]
}
```
**Errors:** `400` bad query value · `401` · `429`

## 2. GET /transactions/{id} – view one

Optional `?strategy=dict` (default) `| linear | binary` selects the lookup algorithm (see DSA section). The response carries `X-Lookup-Strategy` and `X-Lookup-Time-Ns` headers.

**Request**
```bash
curl -u $AUTH -i "$B/transactions/2"
```
**Response – 200 OK**
```json
{"id": 2, "transaction_type": "payment", "amount": 1000.0, "sender": "You", "receiver": "Jane Smith",
 "fee": 0.0, "balance": 1000.0, "financial_transaction_id": "73214484437",
 "timestamp": "2024-05-10 16:31:39", "address": "M-Money",
 "readable_date": "10 May 2024 4:31:46 PM", "body": "TxId: 73214484437. Your payment of 1,000 RWF to Jane Smith 12845 ..."}
```
**Errors:** `400` id not an integer / unknown strategy · `401` · `404` id does not exist

## 3. POST /transactions – create

Required: `transaction_type`, `amount`, `sender`, `receiver`. Optional: `fee` (default 0), `balance`, `financial_transaction_id`, `timestamp` (default: now), `address` (default `API`), `readable_date`, `body`.

**Request**
```bash
curl -u $AUTH -X POST "$B/transactions" -H 'Content-Type: application/json' \
  -d '{"transaction_type":"transfer","amount":1500,"sender":"You","receiver":"Test Person","fee":100}'
```
**Response – 201 Created** (header `Location: /transactions/1692`)
```json
{"id": 1692, "transaction_type": "transfer", "amount": 1500, "sender": "You", "receiver": "Test Person",
 "fee": 100, "balance": null, "financial_transaction_id": null, "timestamp": "2026-12-03 08:32:45",
 "address": "API", "readable_date": null, "body": null}
```
**Errors:** `400` malformed JSON / empty body · `401` · `413` body > 64 KB · `415` not `application/json` · `422` validation (lists every problem)

## 4. PUT /transactions/{id} – update (replace)

Same body rules as POST; the whole record is replaced, `id` is kept. Use PATCH to change only some fields.

**Request**
```bash
curl -u $AUTH -X PUT "$B/transactions/1692" -H 'Content-Type: application/json' \
  -d '{"transaction_type":"transfer","amount":2500,"sender":"You","receiver":"Renamed Person","fee":100}'
```
**Response – 200 OK** – the updated transaction.
**Errors:** `400` · `401` · `404` · `413` · `415` · `422`

### PATCH /transactions/{id} 
```bash
curl -u $AUTH -X PATCH "$B/transactions/1692" -H 'Content-Type: application/json' -d '{"fee": 0}'
```
Returns 200 with the merged record. Same errors as PUT.

## 5. DELETE /transactions/{id}

**Request**
```bash
curl -u $AUTH -X DELETE "$B/transactions/1692"
```
**Response – 200 OK**
```json
{"message": "Transaction 1692 deleted", "id": 1692}
```
**Errors:** `400` · `401` · `404`

## 6. GET /stats 
```bash
curl -u $AUTH "$B/stats"
```
```json
{
 "total_transactions": 1691,
 "first_transaction": "2024-05-10 16:30:51",
 "last_transaction": "2025-01-16 00:13:22",
 "by_type": {
  "deposit": {
   "count": 249,
   "total_amount": 11037800.0,
   "total_fees": 0.0
  },
  "...": "other types omitted"
 }
}
```

## 7. GET /health *(no auth)*
```bash
curl "$B/health"     # {"status": "ok", "records": 1691}
```

---

## Authentication

Send `Authorization: Basic base64(username:password)` (curl's `-u user:pass` does this). Credentials are read from `MOMO_API_USER` / `MOMO_API_PASSWORD`. Failures return `401` with `WWW-Authenticate: Basic realm="MoMo API"`. After **5 failed attempts in 60 s** a client gets `429` + `Retry-After`, even with the correct password, until the window passes.

## Error format

Every error uses the same envelope:
```json
{"error": {"code": 422, "status": "Unprocessable Entity", "message": "Validation failed",
           "details": ["'amount' must be a non-negative number", "'transaction_type' must be one of [...]"]}}
```

| Code | Meaning | Typical cause |
|---|---|---|
| 200 | OK | Successful GET / PUT / PATCH / DELETE |
| 201 | Created | Successful POST |
| 400 | Bad Request | Malformed JSON, empty body, non-numeric id, bad query value |
| 401 | Unauthorized | Missing, malformed or wrong credentials |
| 404 | Not Found | Unknown id or path |
| 405 | Method Not Allowed | e.g. `DELETE /transactions` (see `Allow` header) |
| 413 | Payload Too Large | Body over 64 KB |
| 415 | Unsupported Media Type | Missing `Content-Type: application/json` |
| 422 | Unprocessable Entity | Valid JSON but invalid fields (negative amount, unknown type, extra field, ...) |
| 429 | Too Many Requests | Brute-force throttle after 5 failed logins |
| 500 | Internal Server Error | Unexpected failure (details are logged, never returned) |
