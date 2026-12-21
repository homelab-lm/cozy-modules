import json
from pathlib import Path
import unittest


REQUIRED = {"id", "category", "scope", "activation", "dependencies", "description", "source", "verification"}
VALID_ACTIVATIONS = {"tenant-flag", "platform-package"}


class StorageMetadataTests(unittest.TestCase):
    def test_storage_modules_follow_the_contract(self):
        root = Path(__file__).parents[1]
        for module_file in root.glob("*/module.json"):
            module = json.loads(module_file.read_text())
            self.assertEqual(REQUIRED - module.keys(), set(), module_file)
            self.assertEqual(module["category"], "storage")
            self.assertIn(module["scope"], {"platform", "tenant"})
            self.assertIn(module["activation"]["kind"], VALID_ACTIVATIONS)
            self.assertTrue(module["dependencies"])
            self.assertTrue(module["source"].startswith("https://"))


if __name__ == "__main__":
    unittest.main()
