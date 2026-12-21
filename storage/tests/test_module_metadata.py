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
            self.assertIsInstance(module["dependencies"], list)
            self.assertEqual(module["source"]["owner"], "official")
            self.assertTrue(module["source"]["url"].startswith("https://"))
            self.assertTrue(module["source"]["packageSources"])
            self.assertIn("statusProbe", module)
            self.assertIn(module["statusProbe"]["kind"], {"tenant-module", "helm-release"})


if __name__ == "__main__":
    unittest.main()
