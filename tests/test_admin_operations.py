import copy
import unittest
from types import SimpleNamespace

from ui.operations import apply_change, prepare_change


def module(module_id, **activation):
    return SimpleNamespace(id=module_id, data={"activation": activation})


class Client:
    def __init__(self, resource):
        self.resource = resource
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        if "--ignore-not-found" in args:
            return None
        return copy.deepcopy(self.resource)


class AdminOperationsTests(unittest.TestCase):
    def test_tenant_enable_preserves_other_flags(self):
        client = Client({"metadata": {"resourceVersion": "1"}, "spec": {"etcd": False, "ingress": True}})
        change = prepare_change(module("etcd", field="etcd"), "enable", client)
        self.assertTrue(change["runnable"])
        self.assertEqual(change["patch"], {"metadata": {"resourceVersion": "1"}, "spec": {"etcd": True}})
        apply_change(module("etcd", field="etcd"), "enable", change["revision"], client)
        self.assertEqual(client.calls[-1][0], "patch")

    def test_stale_preview_prevents_patch(self):
        client = Client({"metadata": {"resourceVersion": "2"}, "spec": {"etcd": False}})
        with self.assertRaises(ValueError):
            apply_change(module("etcd", field="etcd"), "enable", "stale", client)
        self.assertEqual([c[0] for c in client.calls], ["get"])

    def test_package_list_is_merged_without_overwriting(self):
        client = Client({"metadata": {"resourceVersion": "1"}, "spec": {"components": {"platform": {"values": {"bundles": {"enabledPackages": ["cozystack.bootbox"]}}}}}})
        change = prepare_change(module("keda", packages=["cozystack.keda"]), "enable", client)
        self.assertEqual(change["patch"]["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"], ["cozystack.bootbox", "cozystack.keda"])

    def test_existing_native_package_does_not_change_platform(self):
        calls = []

        def client(*args):
            calls.append(args)
            return {"metadata": {"name": "cozystack.keda"}}

        change = prepare_change(module("keda"), "enable", client)
        self.assertFalse(change["runnable"])
        self.assertEqual(calls, [("get", "package.cozystack.io/cozystack.keda", "--ignore-not-found", "-o", "json")])

    def test_disable_and_external_providers_require_review(self):
        client = Client({})
        self.assertFalse(prepare_change(module("seaweedfs"), "disable", client)["runnable"])
        self.assertFalse(prepare_change(module("vast-ai"), "enable", client)["runnable"])
        self.assertEqual(client.calls, [])


if __name__ == "__main__":
    unittest.main()
