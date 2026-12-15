import unittest
from collections import Counter
from pathlib import Path

from dsa.parser import normalise, parse_body, parse_xml

XML = Path(__file__).resolve().parent.parent / "data" / "modified_sms_v2.xml"


class ParseBodyTests(unittest.TestCase):
    def test_received(self):
        r = parse_body("You have received 2000 RWF from Jane Smith (*********013) on your mobile money account at "
                       "2024-05-10 16:30:51. Message from sender: . Your new balance:2000 RWF. Financial Transaction Id: 76662021700.")
        self.assertEqual((r["transaction_type"], r["amount"], r["sender"], r["receiver"]), ("received", 2000.0, "Jane Smith", "You"))
        self.assertEqual((r["balance"], r["financial_transaction_id"], r["timestamp"]), (2000.0, "76662021700", "2024-05-10 16:30:51"))

    def test_payment_with_thousands_separator(self):
        r = parse_body("TxId: 73214484437. Your payment of 1,000 RWF to Jane Smith 12845 has been completed at "
                       "2024-05-10 16:31:39. Your new balance: 1,000 RWF. Fee was 0 RWF.")
        self.assertEqual((r["transaction_type"], r["amount"], r["receiver"], r["fee"]), ("payment", 1000.0, "Jane Smith", 0.0))

    def test_transfer_with_fee_and_wrapped_date(self):
        r = parse_body("*165*S*2000 RWF transferred to Alex Doe (250791666666) from 36521838 at 2024- 05-12 20:49:30 . "
                       "Fee was: 100 RWF. New balance: 980 RWF.")
        self.assertEqual((r["transaction_type"], r["amount"], r["fee"], r["timestamp"]), ("transfer", 2000.0, 100.0, "2024-05-12 20:49:30"))

    def test_deposit_withdrawal_airtime_otp(self):
        self.assertEqual(parse_body("*113*R*A bank deposit of 40000 RWF has been added to your mobile money account at 2024-05-11 18:43:49. Your NEW BALANCE :40400 RWF.")["balance"], 40400.0)
        w = parse_body("You A B (*********036) have via agent: Agent Sophia (250790777777), withdrawn 20000 RWF from your mobile money account: 36521838 at 2024-05-26 02:10:27 and ... Fee paid: 350 RWF.")
        self.assertEqual((w["transaction_type"], w["receiver"], w["fee"]), ("withdrawal", "Agent Sophia", 350.0))
        self.assertEqual(parse_body("*162*TxId:1*S*Your payment of 2000 RWF to Airtime with token has been completed at 2024-05-12 11:41:28.")["transaction_type"], "airtime")
        self.assertEqual(parse_body("<#> Dear Customer, your MTN MoMo application one-time password is 123")["transaction_type"], "otp")

    def test_normalise(self):
        self.assertEqual(normalise("a\n  b 2024-\n05-01"), "a b 2024-05-01")


@unittest.skipUnless(XML.exists(), "dataset not present")
class FullDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recs = parse_xml(XML)

    def test_every_sms_becomes_a_record_with_unique_ids(self):
        self.assertGreater(len(self.recs), 1000)
        self.assertEqual(len({r["id"] for r in self.recs}), len(self.recs))

    def test_no_unclassified_and_key_fields_present(self):
        self.assertEqual(Counter(r["transaction_type"] for r in self.recs)["other"], 0)
        for r in self.recs:
            self.assertIsNotNone(r["timestamp"])
            if r["transaction_type"] != "otp":  # OTP SMS are not financial transactions
                self.assertIsNotNone(r["amount"], r["body"])
                self.assertIsNotNone(r["sender"])
                self.assertIsNotNone(r["receiver"])


if __name__ == "__main__":
    unittest.main()
