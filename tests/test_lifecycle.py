import json
from pathlib import Path
import unittest
from unittest.mock import patch

from cozy_modules import lifecycle
from cozy_modules.catalog import load_catalog, load_profile
from cozy_modules.lifecycle import (
    LifecycleError, _cleanup_cleanroom_otel_pvcs, _delete_owned_packages, _orphan_pvcs, _shutdown_steps,
    _wait_absent, _wait_platform_release, disable_modules,
)


ROOT = Path(__file__).parents[1]
DEPENDENT_RELEASES = lifecycle._dependent_releases
BACKUP_DEPENDENT = "velero is required by HelmRelease cozy-backup-controller/backupstrategy-controller"
KEDA_DEPENDENT = "keda is required by HelmRelease tenant-root/autoscaled-app"


def completed(stdout="", returncode=0):
    return type("Result", (), {"returncode": returncode, "stdout": stdout})()


def platform_release(generation, observed=None, ready="True"):
    return completed(json.dumps({
        "metadata": {"generation": generation},
        "status": {"observedGeneration": generation if observed is None else observed,
                   "conditions": [{"type": "Ready", "status": ready}]},
    }))


class FakeClient:
    last = None
    enabled = ["cozystack.keda", "cozystack.nfs-driver"]

    def __init__(self, *_args, **_kwargs):
        FakeClient.last = self
        self.patches = []
        self.package = {"metadata": {"resourceVersion": "7"}, "spec": {"components": {"platform": {"values": {
            "bundles": {"enabledPackages": list(FakeClient.enabled)}}}}}}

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
        self.dependents = patch("cozy_modules.lifecycle._dependent_releases", return_value=[]).start()
        self.addCleanup(patch.stopall)

    def execute(self, module_ids, **kwargs):
        with patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}}), \
             patch("cozy_modules.lifecycle.KubectlClient", FakeClient), \
             patch("cozy_modules.lifecycle._orphan_pvcs", return_value=[]), \
             patch("cozy_modules.lifecycle._read_probe", return_value={"state": "not-found"}), \
             patch("cozy_modules.lifecycle._platform_generation", return_value=8):
            return disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), module_ids, execute=True, **kwargs)

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}})
    def test_default_is_dry_run(self, _status):
        result = disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["keda"])
        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(result["actions"][0]["module"], "keda")

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}})
    def test_dry_run_does_not_include_enabled_dependencies_in_shutdown_targets(self, _status):
        result = disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["hubble"])
        self.assertEqual([item["module"] for item in result["actions"]], ["hubble"])

    def test_protected_module_refuses_and_names_data_loss(self):
        with self.assertRaisesRegex(LifecycleError, "tenant key-value data"):
            disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["etcd"], execute=True)

    def test_velero_is_refused_because_the_platform_owns_it(self):
        with self.assertRaisesRegex(LifecycleError, "Shutdown refused: velero: Cozystack emits cozystack.velero with its system bundle"):
            disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["keda", "velero"], execute=True)

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_removes_only_the_allowlisted_module_package(self, run):
        run.return_value = completed()

        class GonePackageClient:
            @staticmethod
            def read(_target):
                return None

        _delete_owned_packages(GonePackageClient(), Path("/tmp/kubeconfig"), ["keda"])
        command = run.call_args.args[0]
        self.assertEqual(command[-3:], ["cozystack.keda", "--ignore-not-found", "--wait=false"])
        self.assertIn("packages.cozystack.io", command)

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_deletes_a_package_group_with_one_command(self, run):
        run.return_value = completed()

        class GonePackageClient:
            @staticmethod
            def read(_target):
                return None

        _delete_owned_packages(GonePackageClient(), Path("/tmp/kubeconfig"), ["nfs-csi", "keda"])
        self.assertEqual(run.call_count, 1)
        command = run.call_args.args[0]
        self.assertEqual(command[-4:], ["cozystack.nfs-driver", "cozystack.keda", "--ignore-not-found", "--wait=false"])
        self.assertNotIn("cozystack.velero", command)

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_waits_for_platform_release_to_observe_the_bundle_change(self, run):
        run.return_value = platform_release(8)
        _wait_platform_release(Path("/tmp/kubeconfig"))
        command = run.call_args.args[0]
        self.assertIn("cozystack-platform", command)

    @patch("cozy_modules.lifecycle.time.sleep")
    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_platform_wait_requires_a_generation_newer_than_the_one_before_the_patch(self, run, _sleep):
        run.side_effect = [platform_release(8), platform_release(9, observed=8, ready="False"), platform_release(9)]
        _wait_platform_release(Path("/tmp/kubeconfig"), after_generation=8)
        self.assertEqual(run.call_count, 3)

    @patch("cozy_modules.lifecycle.time.sleep")
    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_cleanroom_otel_cleanup_deletes_only_its_trace_pvcs(self, run, _sleep):
        before = {"items": [
            {"metadata": {"name": "vtstorage-db-vtstorage-generic-0"}},
            {"metadata": {"name": "vtstorage-db-vtstorage-generic-1"}},
            {"metadata": {"name": "unrelated-grafana"}},
        ]}
        after = {"items": []}
        run.side_effect = [completed(json.dumps(before)), completed(), completed(), completed(json.dumps(after))]
        _cleanup_cleanroom_otel_pvcs(Path("/tmp/kubeconfig"), {
            "id": "cleanroom", "configuration": {"opentelemetry": {"rootMonitoring": {"namespace": "tenant-root"}}},
        })
        deleted = [item.args[0][item.args[0].index("delete") + 2] for item in run.call_args_list if "delete" in item.args[0]]
        self.assertEqual(deleted, ["vtstorage-db-vtstorage-generic-0", "vtstorage-db-vtstorage-generic-1"])

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {
        "ingress": {"healthy": True}, "seaweedfs": {"healthy": True}}})
    def test_reverse_dependency_blocks_ingress(self, _status):
        with self.assertRaisesRegex(LifecycleError, "ingress is required by active module seaweedfs"):
            disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["ingress"])

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_live_helm_release_dependents_are_found(self, run):
        run.return_value = completed(json.dumps({"items": [
            {"metadata": {"namespace": "cozy-velero", "name": "velero"}, "spec": {}},
            {"metadata": {"namespace": "cozy-backup-controller", "name": "backupstrategy-controller"},
             "spec": {"dependsOn": [{"namespace": "cozy-cilium", "name": "cilium"}, {"namespace": "cozy-velero", "name": "velero"}]}},
            {"metadata": {"namespace": "cozy-keda", "name": "keda"}, "spec": {"dependsOn": [{"name": "unrelated"}]}},
        ]}))
        modules = load_catalog(ROOT)
        self.assertEqual(DEPENDENT_RELEASES(Path("/tmp/kubeconfig"), modules, {"velero", "keda"}), [BACKUP_DEPENDENT])

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_unreadable_helm_releases_cannot_prove_a_shutdown_safe(self, run):
        run.return_value = completed(returncode=1)
        with self.assertRaisesRegex(LifecycleError, "Cannot verify HelmRelease dependents"):
            DEPENDENT_RELEASES(Path("/tmp/kubeconfig"), load_catalog(ROOT), {"velero"})

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}})
    def test_live_dependent_blocks_a_shutdown_by_default(self, _status):
        self.dependents.return_value = [KEDA_DEPENDENT]
        with self.assertRaisesRegex(LifecycleError, "platform dependents: keda is required by HelmRelease "
                                                    "tenant-root/autoscaled-app; pass --allow-platform-dependents"):
            disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["keda"])

    @patch("cozy_modules.lifecycle.kubectl_status", return_value={"modules": {}})
    def test_accepted_live_dependent_is_reported(self, _status):
        self.dependents.return_value = [KEDA_DEPENDENT]
        result = disable_modules(ROOT, self.profile, Path("/tmp/kubeconfig"), ["keda"], allow_platform_dependents=True)
        self.assertEqual(result["platformDependents"], [KEDA_DEPENDENT])

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_volume_verification_catches_released_opentelemetry_pv(self, run):
        run.side_effect = [
            completed(json.dumps({"items": []})),
            completed(json.dumps({"items": [{
                "metadata": {"name": "pvc-abc"},
                "spec": {"claimRef": {"namespace": "tenant-root", "name": "vtstorage-generic"}},
            }]})),
        ]
        self.assertEqual(_orphan_pvcs(Path("/tmp/kubeconfig"), {"opentelemetry"}),
                         ["PV pvc-abc (released claim tenant-root/vtstorage-generic)"])

    @patch("cozy_modules.lifecycle.subprocess.run")
    def test_volume_verification_only_checks_requested_modules(self, run):
        run.side_effect = [
            completed(json.dumps({"items": [{
                "metadata": {"namespace": "tenant-root", "name": "vtstorage-db-vtstorage-generic-0"},
                "spec": {"storageClassName": "replicated"},
            }]})),
            completed(json.dumps({"items": []})),
        ]
        self.assertEqual(_orphan_pvcs(Path("/tmp/kubeconfig"), {"velero"}), [])

    def test_consecutive_package_modules_share_one_step(self):
        self.assertEqual(_shutdown_steps(["nfs-csi", "keda", "opentelemetry", "hubble", "gateway"]),
                         [["nfs-csi", "keda"], ["opentelemetry"], ["hubble"], ["gateway"]])
        self.assertEqual(_shutdown_steps(["nfs-csi", "hubble", "keda"]), [["nfs-csi"], ["hubble"], ["keda"]])

    @patch("cozy_modules.lifecycle.time.sleep")
    def test_cleanup_wait_tolerates_a_transient_read_error(self, _sleep):
        probe = {"kind": "helm-release", "namespace": "cozy-keda", "name": "keda"}
        with patch("cozy_modules.lifecycle._read_probe", side_effect=[{"state": "error"}, {"state": "ready"}, {"state": "not-found"}]):
            _wait_absent("keda", [probe], Path("/tmp/kubeconfig"))
        with patch("cozy_modules.lifecycle._read_probe", return_value={"state": "error"}):
            with self.assertRaisesRegex(LifecycleError, "Cannot verify keda resource cleanup"):
                _wait_absent("keda", [probe], Path("/tmp/kubeconfig"))

    def test_execute_removes_only_selected_package_and_verifies_cleanup(self):
        with patch("cozy_modules.lifecycle._wait_platform_release") as wait, \
             patch("cozy_modules.lifecycle._delete_owned_packages") as delete:
            result = self.execute(["keda"])
        self.assertTrue(result["success"])
        self.assertEqual(result["mode"], "execute")
        self.assertEqual(len(FakeClient.last.patches), 1)
        patch_body = FakeClient.last.patches[0][1]
        packages = patch_body["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"]
        self.assertEqual(packages, ["cozystack.nfs-driver"])
        self.assertEqual(patch_body["metadata"], {"resourceVersion": "7"})
        self.assertEqual(delete.call_args.args[2], ["keda"])
        self.assertEqual(wait.call_args.args[1], 8)
        self.assertEqual(result["verification"], ["owned HelmReleases and workloads absent", "no module PVCs or retained volumes"])
        self.assertEqual(result["packages"], {"removed": ["cozystack.keda"], "recreatedAndRemovedAgain": []})

    def test_execute_removes_a_package_group_in_one_patch_before_waiting_for_the_platform(self):
        events = []
        with patch("cozy_modules.lifecycle._wait_platform_release", side_effect=lambda *_a: events.append("platform")), \
             patch("cozy_modules.lifecycle._delete_owned_packages", side_effect=lambda _c, _k, ids: events.append(("delete", list(ids)))):
            result = self.execute(["keda", "nfs-csi"])
        self.assertEqual(len(FakeClient.last.patches), 1)
        packages = FakeClient.last.patches[0][1]["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"]
        self.assertEqual(packages, [])
        self.assertEqual(events, [("delete", ["nfs-csi", "keda"]), "platform"])
        self.assertEqual(result["packages"]["removed"], ["cozystack.nfs-driver", "cozystack.keda"])

    def test_package_recreated_by_the_platform_is_removed_again(self):
        with patch("cozy_modules.lifecycle._wait_platform_release") as wait, \
             patch("cozy_modules.lifecycle._delete_owned_packages") as delete, \
             patch("cozy_modules.lifecycle._present_packages", side_effect=[["keda"], []]):
            result = self.execute(["keda", "nfs-csi"])
        self.assertEqual([call.args[2] for call in delete.call_args_list], [["nfs-csi", "keda"], ["keda"]])
        self.assertEqual(wait.call_count, 2)
        self.assertEqual(result["packages"]["recreatedAndRemovedAgain"], ["cozystack.keda"])

    def test_package_that_keeps_coming_back_fails_the_shutdown(self):
        with patch("cozy_modules.lifecycle._wait_platform_release"), \
             patch("cozy_modules.lifecycle._delete_owned_packages"), \
             patch("cozy_modules.lifecycle._present_packages", return_value=["keda"]):
            with self.assertRaisesRegex(LifecycleError, "kept being re-created: cozystack.keda"):
                self.execute(["keda"])

    def test_already_removed_bundle_entry_is_not_patched_again(self):
        with patch.object(FakeClient, "enabled", ["cozystack.keycloak"]), \
             patch("cozy_modules.lifecycle._wait_platform_release") as wait, \
             patch("cozy_modules.lifecycle._delete_owned_packages"):
            result = self.execute(["nfs-csi"])
        self.assertEqual(FakeClient.last.patches, [])
        self.assertIsNone(wait.call_args.args[1])
        self.assertTrue(result["success"])

    def test_opentelemetry_enable_recipe_restores_every_field_its_shutdown_changes(self):
        recipes = json.loads((ROOT / "recipes/v1alpha1.json").read_text())["recipes"]
        recipe = next(item for item in recipes if item["id"] == "opentelemetry")
        enable = next(operation for operation in recipe["operations"]
                      if operation["kind"] == "monitoring-merge-patch")["mergePatchTemplate"]["spec"]
        shutdown = lifecycle._target("opentelemetry", self.profile)[1]["spec"]
        self.assertLessEqual(set(shutdown), set(enable))
        self.assertLessEqual(set(shutdown["tracingCollector"]), set(enable["tracingCollector"]))
        self.assertIs(enable["tracingCollector"]["enabled"], True)
        self.assertIs(enable["tracingCentralHost"], True)
        self.assertTrue(enable["tracingStorages"])


if __name__ == "__main__":
    unittest.main()
