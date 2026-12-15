## Team Participation Sheet Link :  https://docs.google.com/spreadsheets/d/1mgMvrlvDVRQHwBMMhB3xWpnMrbRaRjvkP9-R3fpUrGg/edit?usp=sharing

# MoMo SMS Transactions – Secure REST API

A dependency-free (standard library only) REST API over the MoMo SMS dataset `modified_sms_v2.xml`:
XML parsing → JSON, full CRUD with Basic Authentication, documented endpoints, and a linear-search vs dictionary-lookup benchmark.

```
api/            REST API (http.server): server.py, auth.py, store.py
dsa/            XML parser (parser.py), search algorithms (search.py), benchmark (benchmark.py)
data/           modified_sms_v2.xml (input) and transactions.json (parsed output)
docs/           api_docs.md, dsa_results.md/.json, test_evidence.txt
screenshots/    Test evidence (GET, 401, POST, PUT, DELETE, ...)
tests/          27 automated tests (unittest)
report/         PDF report
AI_USAGE_LOG.md   this contain how AI was used 
TEAM_PARTICIPATION sheet For the tasks assigned and completed by each team member
```

## Requirements
Python 3.10+ (developed on 3.13). The API, parser, DSA code and tests use **only the standard library**.
`pip install -r requirements.txt` is needed only for the optional benchmark chart, screenshots and PDF report.

## Setup and run
```bash
git clone  https://github.com/Abdul-Jalil1234/Formative-Two-MoMo-Api.git && change directory into that

# 1. Parse XML -> JSON (also happens automatically on first server start)
python3 dsa/parser.py data/modified_sms_v2.xml data/transactions.json

# 2. Start the API (set your own credentials!)
export MOMO_API_USER=admin
export MOMO_API_PASSWORD='choose-a-password'
python3 -m api.server --port 8000
```
If `MOMO_API_PASSWORD` is unset a demo password (`momo-secret`) is used and a warning is printed.

## Try it
```bash
curl -u admin:momo-secret http://127.0.0.1:8000/transactions/1            # 200
curl -u admin:wrong       http://127.0.0.1:8000/transactions/1            # 401
curl -u admin:momo-secret -X POST http://127.0.0.1:8000/transactions \
     -H 'Content-Type: application/json' \
     -d '{"transaction_type":"transfer","amount":1500,"sender":"You","receiver":"Test Person"}'
```
Full reference with every request/response/error: [docs/api_docs.md](docs/api_docs.md).

## DSA benchmark
```bash
python3 dsa/benchmark.py        # prints a table, writes docs/dsa_results.md and screenshots/dsa_benchmark.png
```

## Tests
```bash
python3 -m unittest discover -s tests -t . -v      # 27 tests: parser, DSA, CRUD, auth, validation, lockout
```

## Beyond the brief
- Parser classifies every SMS (11 types, incl. bundles, cash power, reversals, OTP) and repairs PDF line-wrap damage
- Filtering, search, sorting, pagination · `PATCH` · `/stats` · `/health`
- `GET /transactions/{id}?strategy=linear|binary|dict` exposes the DSA comparison inside the API
- Auth hardening: env-based credentials, PBKDF2-hashed in memory, constant-time compare, brute-force lockout (429)
- Strict validation with descriptive `422` errors, body-size limit, consistent JSON error envelope, thread-safe store
- Binary search added as a third algorithm in the benchmark

## Known limitations
Data is held in memory; POST/PUT/DELETE changes are lost on restart (the XML/JSON files are never modified). Basic Auth must run behind HTTPS in any real deployment (see report).
