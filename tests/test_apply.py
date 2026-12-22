import copy
import unittest
from pathlib import Path

from cozy_modules.apply import ApplyError, apply_profile
from cozy_modules.catalog import load_profile


ROOT = Path(__file__).parents[1]


class Client:
    def __init__(self, resources):
        self.resources = resources
        self.patches = []
        self.waits = []

    def read(self, target):
        return copy.deepcopy(self.resources.get(self._key(target)))

    def merge_patch(self, target, patch):
        self.patches.append((copy.deepcopy(target), copy.deepcopy(patch)))
        current = self.resources[self._key(target)]
        self.assert_version(current, patch)
        self.merge(current, patch)
        current["metadata"]["resourceVersion"] = str(int(current["metadata"]["resourceVersion"]) + 1)
        return copy.deepcopy(current)

    def wait(self, target):
        self.waits.append(copy.deepcopy(target))

    @staticmethod
    def _key(target):
        return target["apiVersion"], target["kind"], target["name"], target.get("namespace")

    @staticmethod
    def assert_version(current, patch):
        if patch["metadata"]["resourceVersion"] != current["metadata"]["resourceVersion"]:
            raise AssertionError("stale resource version")

    @classmethod
    def merge(cls, current, patch):
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(current.get(key), dict):
                cls.merge(current[key], value)
            else:
                current[key] = copy.deepcopy(value)


def resource(api, kind, name, namespace=None, **spec):
    result = {"metadata": {"resourceVersion": "1"}, "spec": spec}
    return (api, kind, name, namespace), result


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(ROOT / "profiles/laboratory.json")
        self.resources = dict([
            resource("apps.cozystack.io/v1alpha1", "Tenant", "root", "tenant-root", ingress=False, monitoring=False, etcd=False, computeplane=False, seaweedfs=False, gateway=False),
            resource("apps.cozystack.io/v1alpha1", "Monitoring", "monitoring", "tenant-root"),
            resource("cozystack.io/v1alpha1", "Package", "cozystack.cozystack-platform", None,
                     components={"platform": {"values": {"bundles": {"enabledPackages": []}}}}),
            resource("cozystack.io/v1alpha1", "Package", "cozystack.networking", None, components={"cilium": {"values": {}}}),
        ])

    def test_default_is_dry_run_and_skips_manual_operations(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"
        profile["modules"]["nfs-csi"]["desired"] = "enabled"
        profile["configuration"]["nfs-csi"] = {"nfs": {"server": "nfs.test", "export": "/exports/test"}, "storageClass": "nfs-test"}
        client = Client(self.resources)
        result = apply_profile(ROOT, profile, client=client)
        self.assertEqual(result["mode"], "server-dry-run")
        self.assertEqual([item["state"] for item in result["applied"]], ["dry-run", "dry-run"])
        self.assertTrue(all("resourceVersion" in patch["metadata"] for _, patch in client.patches))
        self.assertEqual(result["skipped"][0]["kind"], "manifest-template")

    def test_execute_waits_and_preserves_list(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["keda"]["desired"] = "enabled"
        client = Client(self.resources)
        result = apply_profile(ROOT, profile, execute=True, client=client)
        self.assertEqual(result["applied"][0]["state"], "applied")
        self.assertEqual(len(client.waits), 1)
        enabled = self.resources[("cozystack.io/v1alpha1", "Package", "cozystack.cozystack-platform", None)]["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"]
        self.assertEqual(enabled, ["cozystack.keda"])

    def test_absent_targets_fail_before_patch(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"
        with self.assertRaisesRegex(ApplyError, "absent"):
            apply_profile(ROOT, profile, client=Client({}))


if __name__ == "__main__":
    unittest.main()
