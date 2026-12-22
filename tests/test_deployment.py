import unittest
import json
from pathlib import Path
from unittest.mock import patch

from cozy_modules.apply import ApplyError
from cozy_modules.deployment import assert_cluster, install_manager, manager_manifest
from cozy_modules.run_apply import run_apply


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
            self.assertEqual(install_manager(self.profile, Path("config"), execute=False)["state"], "planned")
            command.assert_not_called()

    def test_manager_can_reconcile_after_independent_native_failure(self):
        native = {"success": False, "readyModules": ["ingress", "keycloak"], "failedModules": ["computeplane"]}
        with (
            patch("cozy_modules.run_apply.load_profile", return_value=self.profile),
            patch("cozy_modules.run_apply.assert_cluster"),
            patch("cozy_modules.run_apply.preflight", return_value={"ready": True}),
            patch("cozy_modules.run_apply.apply_profile", return_value=native),
            patch("cozy_modules.run_apply.install_manager", return_value={"state": "ready"}),
            patch("cozy_modules.login.verify_login", return_value={"success": True}),
            patch("cozy_modules.run_apply._record"),
        ):
            result = run_apply(Path(__file__).resolve().parents[1], Path("profile"), Path("config"), execute=True)
        self.assertFalse(result["success"])
        self.assertEqual(result["manager"]["state"], "ready")
        self.assertTrue(result["login"]["success"])

    def test_privileged_package_is_confirmed_before_waiting_for_source(self):
        artifact = self.profile["delivery"]["package"]["reference"]
        url, digest = artifact.rsplit("@", 1)
        image = self.profile["delivery"]["manager"]["image"]
        source = {"spec": {"sourceRef": {"name": "tap-test", "namespace": "cozy-system"}}}
        repository = {"spec": {"url": url, "ref": {"digest": digest}}}
        def response(command, **kwargs):
            if "get" in command and "packagesource" in command:
                return json.dumps(source)
            if "get" in command and "ocirepository" in command:
                return json.dumps(repository)
            if "get" in command and "package" in command:
                return ""
            if "get" in command and "helmrelease" in command:
                return json.dumps({"status": {"lastAttemptedRevision": "0.3.0"}})
            if "get" in command and "deployment" in command:
                return json.dumps({"spec": {"template": {"spec": {"containers": [{"name": "manager", "image": image}]}}}, "status": {"readyReplicas": 1}})
            if "get" in command and "keycloakrealmusers.v1.edp.epam.com/cozy-modules-bootstrap-user" in command:
                return json.dumps({"status": {"value": "OK"}})
            return ""
        self.profile["delivery"]["auth"] = {"bootstrapUser": {"enabled": True}}
        with patch("cozy_modules.deployment.run_command", side_effect=response) as command:
            result = install_manager(self.profile, Path("config"), execute=True)
        calls = command.call_args_list
        created = next(i for i, call in enumerate(calls) if call.kwargs.get("body", {}).get("kind") == "Package" and "--dry-run=server" not in call.args[0])
        waited = next(i for i, call in enumerate(calls) if "wait" in call.args[0] and "packagesource/homelab.cozy-modules" in call.args[0])
        self.assertLess(created, waited)
        self.assertEqual(result["state"], "ready")
