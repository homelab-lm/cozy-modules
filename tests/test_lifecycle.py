from pathlib import Path
import unittest
from unittest.mock import patch

from cozy_modules.catalog import load_profile
from cozy_modules.lifecycle import LifecycleError, _orphan_pvcs, disable_modules


ROOT = Path(__file__).parents[1]


class FakeClient:
    last = None

    def __init__(self, *_args, **_kwargs):
        FakeClient.last = self
        self.patches = []
        self.package = {"metadata": {"resourceVersion": "7"}, "spec": {"components": {"platform": {"values": {
            "bundles": {"enabledPackages": ["cozystack.keda", "cozystack.velero"]}}}}}}

    def read(self, target):
        if target["kind"] == "Package" and target["name"] == "cozystack.cozystack-platform":
            return self.package
        return None

    def merge_patch(self, target, patch):
        self.patches.append((target, patch))
        return {}


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(ROOT / "profiles/acceptance/core.json")

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}})
    def test_default_is_dry_run(self, _status):
        result = disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["keda"])
        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(result["actions"][0]["module"], "keda")

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}})
    def test_dry_run_does_not_include_enabled_dependencies_in_shutdown_targets(self, _status):
        result = disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["velero"])
        self.assertEqual([item["module"] for item in result["actions"]], ["velero"])

    def test_protected_module_refuses_and_names_data_loss(self):
        with self.assertRaisesRegex(LifecycleError, "tenant key-value data"):
            disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["etcd"], execute=True)

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {
        "ingress": {"healthy": True}, "seaweedfs": {"healthy": True}}})
    def test_reverse_dependency_blocks_ingress(self, _status):
        with self.assertRaisesRegex(LifecycleError, "ingress is required by active module seaweedfs"):
            disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["ingress"])

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_volume_verification_catches_released_opentelemetry_pv(self, run):
        import json
        run.side_effect = [
            type("Result", (), {"returncode": 0, "stdout": json.dumps({"items": []})})(),
            type("Result", (), {"returncode": 0, "stdout": json.dumps({"items": [{
                "metadata": {"name": "pvc-abc"},
                "spec": {"claimRef": {"namespace": "tenant-root", "name": "vtstorage-generic"}},
            }]})})(),
        ]
        self.assertEqual(_orphan_pvcs(Path("/tmp/kubeconfig")), ["PV pvc-abc (released claim tenant-root/vtstorage-generic)"])

    @patch("cozy_modules.lifecycle._orphan_pvcs", return_value=[])
    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}})
    @patch("cozy_modules.lifecycle.KubectlClient", FakeClient)
    def test_execute_removes_only_selected_package_and_verifies_cleanup(self, _status, _pvcs):
        with patch("cozy_modules.lifecycle._read_probe", return_value={"state": "not-found"}):
            result = disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["keda"], execute=True)
        self.assertTrue(result["success"])
        self.assertEqual(result["mode"], "execute")
        patch_body = FakeClient.last.patches[0][1]
        packages = patch_body["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"]
        self.assertEqual(packages, ["cozystack.velero"])
        self.assertEqual(result["verification"], ["owned HelmReleases and workloads absent", "no module PVCs or retained volumes"])


if __name__ == "__main__":
    unittest.main()
