import copy
from pathlib import Path
import unittest

from cozy_modules.catalog import load_profile
from cozy_modules.recipes import render_recipe
from cozy_modules.reconcile import ReadError, plan_recipe_drift, read_target


ROOT = Path(__file__).resolve().parents[1]


class ConfigurationDriftTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(ROOT / "profiles/laboratory.json")

    def test_hubble_compares_only_declared_fields_and_returns_resource_version(self):
        operation = render_recipe(ROOT, "hubble", self.profile)["operations"][0]
        current = copy.deepcopy(operation["mergePatch"])
        current["metadata"] = {"resourceVersion": "42"}
        current["spec"]["components"]["cilium"]["values"]["cilium"]["hubble"]["peerService"]["clusterDomain"] = "cluster.local"
        current["spec"]["unrelated"] = {"password": "do-not-report"}
        result = plan_recipe_drift(ROOT, "hubble", self.profile, client=lambda target: current)
        self.assertEqual(result["state"], "drift")
        self.assertEqual(result["operations"][0]["resourceVersion"], "42")
        self.assertEqual(len(result["differences"]), 1)
        self.assertTrue(result["differences"][0]["path"].endswith("peerService.clusterDomain"))
        self.assertNotIn("do-not-report", str(result))

    def test_package_membership_is_additive(self):
        current = {"metadata": {"resourceVersion": "2"}, "spec": {"components": {"platform": {"values": {"bundles": {"enabledPackages": ["existing", "cozystack.keda"]}}}}}}
        result = plan_recipe_drift(ROOT, "keda", self.profile, client=lambda target: current)
        self.assertEqual(result["state"], "in-sync")
        current["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"] = ["existing"]
        result = plan_recipe_drift(ROOT, "keda", self.profile, client=lambda target: current)
        self.assertEqual(result["differences"][0]["missingItems"], ["cozystack.keda"])

    def test_missing_required_configuration_does_not_read_cluster(self):
        def fail(target):
            raise AssertionError("Blocked recipe must not perform reads")
        self.assertEqual(plan_recipe_drift(ROOT, "nfs-csi", self.profile, client=fail)["state"], "blocked")
        self.assertEqual(plan_recipe_drift(ROOT, "bootbox", self.profile, client=fail)["state"], "disabled")

    def test_read_error_is_unknown_not_drift(self):
        def denied(target):
            raise ReadError("Kubernetes rejected the configuration read.")
        result = plan_recipe_drift(ROOT, "etcd", self.profile, client=denied)
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["differences"], [])

    def test_secret_resource_not_allowed(self):
        with self.assertRaises(ReadError):
            read_target({"apiVersion": "v1", "kind": "Secret", "name": "private"})
