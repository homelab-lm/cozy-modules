import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cozy_modules.catalog import CatalogError, validate_catalog
from cozy_modules.evidence import evidence_for, load_evidence


class VerificationTests(unittest.TestCase):
    def test_verification_matrix_matches_catalog(self):
        root = Path(__file__).resolve().parents[1]
        catalog = validate_catalog(root)
        records = load_evidence(root)
        self.assertEqual(set(catalog), set(records))
        for module_id, entries in records.items():
            self.assertEqual(entries, evidence_for(root, module_id))
            self.assertTrue(entries)
            for entry in entries:
                self.assertTrue(entry["result"].strip())
                self.assertTrue(entry["summary"].strip())
                self.assertTrue(entry["sources"])
                self.assertIn(entry["staleness"], {"current", "unknown-until-live-revision-match", "historical-only"})

    def test_evidence_does_not_claim_external_runtime_is_local(self):
        root = Path(__file__).resolve().parents[1]
        evidence = load_evidence(root)
        for module_id in ("hami", "nvidia-gpu-operator", "runpod", "ubuntu", "vast-ai"):
            entry = evidence[module_id][0]
            self.assertIn("Remote" if module_id in {"hami", "nvidia-gpu-operator", "ubuntu"} else "external", entry["scope"])
            self.assertEqual(entry["staleness"], "historical-only")

    def test_evidence_rejects_missing_historical_context(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "verification.json").write_text('{"modules":{"sample":[{"result":"ready"}]}}')
            with self.assertRaises(CatalogError):
                load_evidence(root)


if __name__ == "__main__":
    unittest.main()
