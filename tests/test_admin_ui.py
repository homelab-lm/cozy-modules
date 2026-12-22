import unittest
from pathlib import Path


class AdminUITests(unittest.TestCase):
    def test_inventory_distinguishes_configuration_observation_and_history(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "ui" / "index.html").read_text()
        self.assertIn("Desired configuration:", html)
        self.assertIn("Historical", html)
        self.assertIn("disabled (neutral)", html)
        self.assertIn("Plan-only or blocked", html)
        self.assertIn("Tenant module guide", html)
        self.assertIn("Native tenant modules", html)
        self.assertIn("External providers", html)
        self.assertIn("Component version:", html)
        self.assertIn("Artifact revision:", html)
        self.assertIn("evidenceSourceUrl", html)
        self.assertIn("url.protocol === 'https:'", html)


if __name__ == "__main__":
    unittest.main()
