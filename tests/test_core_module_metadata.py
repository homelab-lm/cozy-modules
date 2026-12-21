"""Focused contract checks for modules owned by the core workstream."""

import json
import unittest
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[1]
MODULES = {
    "core": ("ingress", "monitoring", "etcd", "computeplane"),
    "hardware": ("bootbox",),
}
REQUIRED_KEYS = {
    "id",
    "category",
    "scope",
    "activation",
    "dependencies",
    "description",
    "source",
    "verification",
}
ACTIVATION_KINDS = {
    "tenant-flag",
    "platform-package",
    "platform-value",
    "monitoring-value",
    "tenant-addon",
    "adopted",
    "external",
}


class CoreModuleMetadataTests(unittest.TestCase):
    def test_metadata_matches_the_core_contract(self):
        for category, module_ids in MODULES.items():
            for module_id in module_ids:
                with self.subTest(module_id=module_id):
                    path = REPOSITORY / category / module_id / "module.json"
                    metadata = json.loads(path.read_text())

                    self.assertTrue(REQUIRED_KEYS.issubset(metadata))
                    self.assertEqual("v1alpha1", metadata["schemaVersion"])
                    self.assertEqual(module_id, metadata["id"])
                    self.assertEqual(category, metadata["category"])
                    self.assertIn(metadata["scope"], {"platform", "tenant", "tenant-kubernetes", "external"})
                    self.assertIn(metadata["activation"]["kind"], ACTIVATION_KINDS)
                    self.assertIsInstance(metadata["dependencies"], list)
                    self.assertTrue(metadata["description"])
                    self.assertTrue(metadata["source"]["url"].startswith("https://"))
                    self.assertTrue(metadata["verification"]["readiness"])
                    self.assertTrue(metadata["verification"]["functional"])

    def test_native_controls_declare_their_exact_field_or_package(self):
        for module_id in ("ingress", "monitoring", "etcd", "computeplane"):
            path = REPOSITORY / "core" / module_id / "module.json"
            metadata = json.loads(path.read_text())
            self.assertEqual("tenant-flag", metadata["activation"]["kind"])
            self.assertEqual(module_id, metadata["activation"]["field"])

        bootbox = json.loads((REPOSITORY / "hardware" / "bootbox" / "module.json").read_text())
        self.assertEqual("platform-package", bootbox["activation"]["kind"])
        self.assertEqual(["cozystack.bootbox"], bootbox["activation"]["packages"])

    def test_platform_package_probe_uses_the_manager_contract(self):
        bootbox = json.loads((REPOSITORY / "hardware" / "bootbox" / "module.json").read_text())
        probe = bootbox["statusProbe"]["resources"][0]
        self.assertEqual("helm-release", probe["kind"])
        self.assertEqual("cozy-bootbox", probe["namespace"])
        self.assertEqual("bootbox", probe["name"])
        self.assertEqual("Ready", probe["condition"])

    def test_each_module_has_a_reviewable_desired_state_example(self):
        for category, module_ids in MODULES.items():
            for module_id in module_ids:
                with self.subTest(module_id=module_id):
                    path = REPOSITORY / category / module_id / "values.example.yaml"
                    self.assertTrue(path.is_file())
                    self.assertIn("Desired state", path.read_text())


if __name__ == "__main__":
    unittest.main()
