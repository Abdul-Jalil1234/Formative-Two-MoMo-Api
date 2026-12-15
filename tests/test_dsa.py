import unittest

from dsa.search import binary_search, build_index, dict_lookup, linear_search


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.recs = [{"id": i, "amount": i * 10} for i in range(1, 51)]  # 50 >= 20 records
        self.index = build_index(self.recs)
        self.ids = [r["id"] for r in self.recs]

    def test_all_strategies_agree_for_every_id(self):
        for i in self.ids:
            a, b, c = linear_search(self.recs, i), dict_lookup(self.index, i), binary_search(self.recs, self.ids, i)
            self.assertEqual(a, b); self.assertEqual(b, c); self.assertEqual(a["id"], i)

    def test_missing_ids(self):
        for bad in (0, 51, -3):
            self.assertIsNone(linear_search(self.recs, bad))
            self.assertIsNone(dict_lookup(self.index, bad))
            self.assertIsNone(binary_search(self.recs, self.ids, bad))

    def test_empty(self):
        self.assertIsNone(linear_search([], 1)); self.assertIsNone(binary_search([], [], 1))


if __name__ == "__main__":
    unittest.main()
