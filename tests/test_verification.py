import json
import unittest
from pathlib import Path

from cozy_modules.catalog import validate_catalog


class VerificationTests(unittest.TestCase):
    def test_verification_matrix_matches_catalog(self):
        root = Path(__file__).resolve().parents[1]
        catalog = validate_catalog(root)
        records = json.loads((root / "verification.json").read_text())["modules"]
        self.assertEqual(set(catalog), set(records))
        for entry in records.values():
            self.assertTrue(entry["result"].strip())
            self.assertTrue(entry["summary"].strip())


if __name__ == "__main__":
    unittest.main()
