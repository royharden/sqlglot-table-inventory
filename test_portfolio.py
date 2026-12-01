"""Functional checks for the standalone synthetic SQL inventory."""

import json
from pathlib import Path
import unittest

from table_inventory import inventory


class InventoryCases(unittest.TestCase):
    def test_fixture_results(self):
        path = Path(__file__).with_name("fixtures") / "cases.json"
        for case in json.loads(path.read_text(encoding="utf-8")):
            with self.subTest(case=case["name"]):
                if case["dialect"] == "sqlite":
                    self.assertEqual(inventory(case["sql"].encode()), case["out"])

    def test_deduplicated_join_results(self):
        raw = b"SELECT a.id FROM alpha AS a JOIN alpha AS b ON a.id=b.id"
        self.assertEqual(inventory(raw), {"tables": ["alpha"]})

    def test_input_boundary(self):
        exact = b"SELECT 1".ljust(2048)
        self.assertEqual(inventory(exact), {"tables": []})
        self.assertEqual(inventory(exact + b" "), {"error": "INVALID_INPUT"})


if __name__ == "__main__":
    unittest.main()
