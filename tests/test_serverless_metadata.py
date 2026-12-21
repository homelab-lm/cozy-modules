import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "id",
    "category",
    "scope",
    "owner",
    "activation",
    "dependencies",
    "description",
    "source",
    "verification",
    "statusProbe",
    "disableMode",
    "testTier",
}


class ModuleMetadataTests(unittest.TestCase):
    def test_serverless_modules_have_a_complete_contract(self):
        paths = sorted((ROOT / "serverless").glob("*/module.json"))
        self.assertEqual([path.parent.name for path in paths], ["keda", "knative", "kserve"])
        for path in paths:
            data = json.loads(path.read_text())
            self.assertEqual(set(data), REQUIRED, path)
            self.assertEqual(data["id"], path.parent.name)
            self.assertEqual(data["category"], "serverless")
            self.assertIn(data["scope"], {"platform", "tenant", "tenant-kubernetes", "external"})
            self.assertIn(data["activation"]["kind"], {"platform-package", "adopted"})
            self.assertIsInstance(data["dependencies"], list)
            self.assertTrue(data["verification"])
            self.assertIsInstance(data["statusProbe"], dict)

    def test_adopted_modules_cannot_claim_automatic_uninstall(self):
        for path in (ROOT / "serverless").glob("*/module.json"):
            data = json.loads(path.read_text())
            if data["owner"] == "adopted":
                self.assertEqual(data["disableMode"], "manual-adoption")


if __name__ == "__main__":
    unittest.main()
