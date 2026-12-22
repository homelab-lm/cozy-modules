import unittest
from pathlib import Path
from unittest.mock import patch

from cozy_modules.apply import ApplyError
from cozy_modules.deployment import assert_cluster, install_manager, manager_manifest


class ManagerDeploymentTest(unittest.TestCase):
    def setUp(self):
        self.profile = {
            "id": "cleanroom", "clusterApiServer": "https://new.example.test:6443",
            "delivery": {"package": {"reference": "oci://ghcr.io/example/modules@sha256:" + "a" * 64},
                         "manager": {"namespace": "cozy-modules-system", "image": "ghcr.io/example/manager@sha256:" + "b" * 64}},
        }

    def test_cluster_mismatch_fails(self):
        with patch("cozy_modules.deployment.run_command", return_value="https://other.example.test:6443"):
            with self.assertRaises(ApplyError):
                assert_cluster(self.profile, Path("config"))

    def test_manifest_embeds_exact_profile_and_dry_run_never_taps(self):
        values = manager_manifest(self.profile)["spec"]["components"]["manager"]["values"]
        self.assertNotIn("package", values)
        self.assertEqual(values["manager"]["profileData"], self.profile)
        with patch("cozy_modules.deployment.run_command") as command:
            self.assertEqual(install_manager(self.profile, Path("config"), "cozypkg", execute=False)["state"], "planned")
            command.assert_not_called()
