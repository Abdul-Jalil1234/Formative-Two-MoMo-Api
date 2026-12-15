import base64
import http.client
import json
import threading
import unittest
from pathlib import Path

from api.server import Handler, load_records, make_server

Handler.log_message = lambda *a, **k: None  # keep test output quiet

DATA = Path(__file__).resolve().parent.parent / "data" / "transactions.json"
GOOD = {"Authorization": "Basic " + base64.b64encode(b"tester:s3cret!").decode()}
BAD = {"Authorization": "Basic " + base64.b64encode(b"tester:wrong").decode()}
NEW = {"transaction_type": "transfer", "amount": 1500, "sender": "You", "receiver": "Test Person", "fee": 100}


class ApiBase(unittest.TestCase):
    max_failures = 10_000  # only LockoutTests lowers this

    @classmethod
    def setUpClass(cls):
        if cls is ApiBase:
            raise unittest.SkipTest("abstract base")
        cls.srv = make_server("127.0.0.1", 0, load_records(DATA), "tester", "s3cret!", cls.max_failures)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def call(self, method, path, body=None, headers=GOOD, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = dict(headers)
        data = raw
        if body is not None:
            data = json.dumps(body); h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        txt = r.read().decode()
        c.close()
        return r.status, (json.loads(txt) if txt else None), r


class CrudTests(ApiBase):
    def test_list_all(self):
        s, j, _ = self.call("GET", "/transactions")
        self.assertEqual(s, 200)
        self.assertEqual(j["total"], j["count"])
        self.assertGreater(j["total"], 1000)

    def test_list_pagination_filter_sort_search(self):
        s, j, _ = self.call("GET", "/transactions?limit=5&offset=2")
        self.assertEqual((s, j["count"], j["data"][0]["id"]), (200, 5, 3))
        s, j, _ = self.call("GET", "/transactions?type=deposit&limit=3")
        self.assertTrue(all(r["transaction_type"] == "deposit" for r in j["data"]))
        s, j, _ = self.call("GET", "/transactions?sort=-amount&limit=2")
        self.assertGreaterEqual(j["data"][0]["amount"], j["data"][1]["amount"])
        s, j, _ = self.call("GET", "/transactions?q=jane&limit=3")
        self.assertGreater(j["total"], 0)
        s, j, _ = self.call("GET", "/transactions?min_amount=40000&max_amount=50000")
        self.assertTrue(all(40000 <= r["amount"] <= 50000 for r in j["data"]))

    def test_get_one_with_every_strategy(self):
        for strat in ("dict", "linear", "binary"):
            s, j, r = self.call("GET", f"/transactions/7?strategy={strat}")
            self.assertEqual((s, j["id"]), (200, 7))
            self.assertEqual(r.getheader("X-Lookup-Strategy"), strat)
            self.assertGreaterEqual(int(r.getheader("X-Lookup-Time-Ns")), 0)

    def test_get_errors(self):
        self.assertEqual(self.call("GET", "/transactions/99999999")[0], 404)
        self.assertEqual(self.call("GET", "/transactions/abc")[0], 400)
        self.assertEqual(self.call("GET", "/transactions/1?strategy=magic")[0], 400)
        self.assertEqual(self.call("GET", "/transactions?limit=-1")[0], 400)
        self.assertEqual(self.call("GET", "/transactions?type=nope")[0], 400)
        self.assertEqual(self.call("GET", "/nope")[0], 404)

    def test_post_put_patch_delete_lifecycle(self):
        s, j, r = self.call("POST", "/transactions", NEW)
        self.assertEqual(s, 201)
        new_id = j["id"]
        self.assertEqual(r.getheader("Location"), f"/transactions/{new_id}")
        self.assertEqual(self.call("GET", f"/transactions/{new_id}")[1]["receiver"], "Test Person")
        # every strategy still finds it (list, index and id-list stayed in sync)
        for strat in ("linear", "binary"):
            self.assertEqual(self.call("GET", f"/transactions/{new_id}?strategy={strat}")[0], 200)

        s, j, _ = self.call("PUT", f"/transactions/{new_id}", {**NEW, "amount": 2500, "receiver": "Renamed"})
        self.assertEqual((s, j["amount"], j["receiver"], j["id"]), (200, 2500, "Renamed", new_id))

        s, j, _ = self.call("PATCH", f"/transactions/{new_id}", {"fee": 0})
        self.assertEqual((s, j["fee"], j["receiver"]), (200, 0, "Renamed"))

        s, j, _ = self.call("DELETE", f"/transactions/{new_id}")
        self.assertEqual(s, 200)
        for strat in ("dict", "linear", "binary"):
            self.assertEqual(self.call("GET", f"/transactions/{new_id}?strategy={strat}")[0], 404)
        self.assertEqual(self.call("DELETE", f"/transactions/{new_id}")[0], 404)

    def test_ids_are_never_reused(self):
        a = self.call("POST", "/transactions", NEW)[1]["id"]
        self.call("DELETE", f"/transactions/{a}")
        b = self.call("POST", "/transactions", NEW)[1]["id"]
        self.assertGreater(b, a)

    def test_put_and_patch_unknown_id(self):
        self.assertEqual(self.call("PUT", "/transactions/99999999", NEW)[0], 404)
        self.assertEqual(self.call("PATCH", "/transactions/99999999", {"fee": 1})[0], 404)

    def test_validation_errors(self):
        s, j, _ = self.call("POST", "/transactions", {"amount": -5, "transaction_type": "bogus", "extra": 1})
        self.assertEqual(s, 422)
        self.assertGreaterEqual(len(j["error"]["details"]), 3)
        self.assertEqual(self.call("POST", "/transactions", {**NEW, "timestamp": "yesterday"})[0], 422)
        self.assertEqual(self.call("POST", "/transactions", {**NEW, "amount": True})[0], 422)
        self.assertEqual(self.call("POST", "/transactions", [1, 2])[0], 422)
        self.assertEqual(self.call("PUT", "/transactions/1", {"amount": 1})[0], 422)  # PUT needs full body

    def test_malformed_and_missing_body(self):
        s, _, _ = self.call("POST", "/transactions", raw="{not json", headers={**GOOD, "Content-Type": "application/json"})
        self.assertEqual(s, 400)
        self.assertEqual(self.call("POST", "/transactions", headers={**GOOD, "Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.call("POST", "/transactions", raw="x=1", headers={**GOOD, "Content-Type": "text/plain"})[0], 415)
        big = {**NEW, "body": "x" * 70000}
        self.assertEqual(self.call("POST", "/transactions", big)[0], 413)

    def test_method_not_allowed(self):
        s, _, r = self.call("DELETE", "/transactions")
        self.assertEqual(s, 405)
        self.assertIn("POST", r.getheader("Allow"))
        self.assertEqual(self.call("POST", "/transactions/1", NEW)[0], 405)

    def test_stats_and_health(self):
        s, j, _ = self.call("GET", "/stats")
        self.assertEqual(s, 200)
        self.assertIn("deposit", j["by_type"])
        s, j, _ = self.call("GET", "/health", headers={})  # public
        self.assertEqual((s, j["status"]), (200, "ok"))


class AuthTests(ApiBase):
    def test_no_credentials(self):
        s, j, r = self.call("GET", "/transactions", headers={})
        self.assertEqual(s, 401)
        self.assertIn("Basic", r.getheader("WWW-Authenticate"))
        self.assertEqual(j["error"]["code"], 401)

    def test_wrong_password_and_wrong_user(self):
        self.assertEqual(self.call("GET", "/transactions", headers=BAD)[0], 401)
        wrong_user = {"Authorization": "Basic " + base64.b64encode(b"other:s3cret!").decode()}
        self.assertEqual(self.call("GET", "/transactions/1", headers=wrong_user)[0], 401)

    def test_malformed_headers(self):
        for h in ("Basic !!!notbase64", "Bearer abc", "Basic " + base64.b64encode(b"nocolon").decode()):
            self.assertEqual(self.call("GET", "/transactions", headers={"Authorization": h})[0], 401, h)

    def test_every_method_is_protected(self):
        for m, p in (("GET", "/transactions"), ("GET", "/transactions/1"), ("POST", "/transactions"),
                     ("PUT", "/transactions/1"), ("PATCH", "/transactions/1"), ("DELETE", "/transactions/1"), ("GET", "/stats")):
            s, _, _ = self.call(m, p, NEW if m in ("POST", "PUT", "PATCH") else None, headers={})
            self.assertEqual(s, 401, f"{m} {p}")

    def test_unauthenticated_delete_does_not_delete(self):
        self.call("DELETE", "/transactions/2", headers={})
        self.assertEqual(self.call("GET", "/transactions/2")[0], 200)


class LockoutTests(ApiBase):
    max_failures = 5

    def test_brute_force_is_throttled_then_blocked_even_with_correct_password(self):
        codes = [self.call("GET", "/transactions/1", headers=BAD)[0] for _ in range(5)]
        self.assertEqual(codes, [401] * 5)
        s, j, r = self.call("GET", "/transactions/1", headers=GOOD)
        self.assertEqual(s, 429)
        self.assertGreater(int(r.getheader("Retry-After")), 0)


if __name__ == "__main__":
    unittest.main()
