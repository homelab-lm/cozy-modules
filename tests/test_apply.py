import copy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cozy_modules.apply import ApplyError, ConflictError, KubectlClient, apply_profile
from cozy_modules.catalog import load_catalog, load_profile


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

    def create(self, manifest):
        target = {
            "apiVersion": manifest["apiVersion"],
            "kind": manifest["kind"],
            "name": manifest["metadata"]["name"],
            "namespace": manifest["metadata"].get("namespace"),
        }
        key = self._key(target)
        if key in self.resources:
            raise RuntimeError("already exists")
        self.resources[key] = {"metadata": {"resourceVersion": "1"}, "spec": copy.deepcopy(manifest.get("spec", {}))}
        return copy.deepcopy(self.resources[key])

    def wait(self, target):
        self.waits.append(copy.deepcopy(target))

    def wait_target(self, target):
        current = self.read(target)
        if current is None:
            raise ApplyError("Dependent native target did not appear.")
        return current

    def wait_module(self, module, profile):
        self.waits.append(module.id)
        return {"state": "enabled", "healthy": True, "evidence": [{"probe": module.id}]}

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
    def test_new_tenant_waits_for_ready_not_just_stable_version(self):
        client = KubectlClient(execute=True)
        pending = {"metadata": {"resourceVersion": "1"}, "status": {"conditions": []}}
        ready = {"metadata": {"resourceVersion": "2"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        with patch.object(client, "read", side_effect=[pending, pending, ready]), patch("cozy_modules.apply.time.sleep"):
            self.assertEqual(client.wait_target({"kind": "Tenant"}), ready)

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

    def test_dry_run_defers_missing_generated_target(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"
        result = apply_profile(ROOT, profile, client=Client({}))
        self.assertTrue(result["success"])
        self.assertEqual(result["applied"][0]["state"], "deferred")

    def test_execute_fails_closed_when_generated_target_never_appears(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"
        result = apply_profile(ROOT, profile, execute=True, client=Client({}))
        self.assertFalse(result["success"])
        self.assertIn("did not appear", result["errors"][0]["error"])

    def test_blocked_recipe_stops_before_any_patch(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["nfs-csi"]["desired"] = "enabled"
        client = Client(self.resources)
        with self.assertRaisesRegex(ApplyError, "Preflight failed"):
            apply_profile(ROOT, profile, client=client)
        self.assertEqual(client.patches, [])

    def test_disabled_external_runbooks_are_reported(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        client = Client(self.resources)
        result = apply_profile(ROOT, profile, client=client)
        self.assertEqual(result["disabledExternalRunbooks"], ["proxmox", "runpod", "ubuntu", "vast-ai"])

    def test_partial_failure_keeps_operation_evidence_and_stops(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"
        profile["modules"]["ingress"]["desired"] = "enabled"

        class FailingClient(Client):
            def merge_patch(self, target, patch):
                if target["name"] == "root" and patch["spec"].get("etcd") is True:
                    raise RuntimeError("conflict")
                return super().merge_patch(target, patch)

        result = apply_profile(ROOT, profile, execute=True, client=FailingClient(self.resources))
        self.assertFalse(result["success"])
        self.assertEqual(result["applied"][0]["module"], "ingress")
        self.assertEqual(result["errors"], [{"module": "etcd", "kind": "tenant-merge-patch", "error": "conflict", "attempts": []}])

    def test_independent_native_module_continues_after_failure(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"
        profile["modules"]["keda"]["desired"] = "enabled"

        class FailingEtcd(Client):
            def merge_patch(self, target, patch):
                if patch["spec"].get("etcd") is True:
                    raise RuntimeError("transient API failure")
                return super().merge_patch(target, patch)

        result = apply_profile(ROOT, profile, execute=True, client=FailingEtcd(self.resources))
        self.assertFalse(result["success"])
        self.assertEqual(result["failedModules"], ["etcd"])
        self.assertEqual(result["readyModules"], ["keda"])

    def test_module_readiness_waits_after_all_module_operations(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["keycloak"]["desired"] = "enabled"
        client = Client(self.resources)
        result = apply_profile(ROOT, profile, execute=True, client=client)
        self.assertTrue(result["success"])
        self.assertEqual([item["kind"] for item in result["applied"]], ["package-enable", "platform-package-merge-patch"])
        self.assertEqual(client.waits, ["keycloak"])

    def test_in_sync_native_operation_still_requires_readiness(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["keda"]["desired"] = "enabled"
        platform = self.resources[("cozystack.io/v1alpha1", "Package", "cozystack.cozystack-platform", None)]
        platform["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"] = ["cozystack.keda"]
        client = Client(self.resources)
        result = apply_profile(ROOT, profile, execute=True, client=client)
        self.assertTrue(result["success"])
        self.assertEqual(result["applied"][0]["state"], "in-sync")
        self.assertEqual(result["applied"][0]["readiness"]["healthy"], True)
        self.assertEqual(client.waits, ["keda"])

    def test_opentelemetry_can_create_an_explicitly_requested_child_tenant(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["monitoring"]["desired"] = "enabled"
        profile["modules"]["opentelemetry"]["desired"] = "enabled"
        profile["configuration"]["opentelemetry"]["childTenant"] = {
            "namespace": "tenant-root", "name": "traces", "create": True,
        }
        client = Client(self.resources)
        result = apply_profile(ROOT, profile, execute=True, client=client)
        self.assertTrue(result["success"])
        created = next(item for item in result["applied"] if item["kind"] == "tenant-create-if-requested")
        self.assertEqual(created["state"], "created")
        self.assertIn(("apps.cozystack.io/v1alpha1", "Tenant", "traces", "tenant-root"), client.resources)

    def test_opentelemetry_requires_existing_child_tenant_without_create(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["monitoring"]["desired"] = "enabled"
        profile["modules"]["opentelemetry"]["desired"] = "enabled"
        profile["configuration"]["opentelemetry"]["childTenant"] = {
            "namespace": "tenant-root", "name": "traces", "create": False,
        }
        result = apply_profile(ROOT, profile, client=Client(self.resources))
        self.assertFalse(result["success"])
        self.assertIn("requires an existing target Tenant", result["errors"][0]["error"])

    def test_child_tenant_patch_is_deferred_after_server_dry_run_create(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["monitoring"]["desired"] = "enabled"
        profile["modules"]["opentelemetry"]["desired"] = "enabled"
        profile["configuration"]["opentelemetry"]["childTenant"] = {
            "namespace": "tenant-root", "name": "traces", "create": True,
        }
        client = Client(self.resources)
        with patch.object(client, "create", return_value={"metadata": {"resourceVersion": "0"}}):
            result = apply_profile(ROOT, profile, client=client)
        self.assertTrue(result["success"])
        self.assertEqual(result["applied"][-1]["state"], "deferred")

    def test_resource_version_conflict_fails_without_retry(self):
        client = KubectlClient(execute=True)
        target = {"apiVersion": "cozystack.io/v1alpha1", "kind": "Package", "name": "cozystack.cozystack-platform"}
        with patch("cozy_modules.apply.subprocess.run", return_value=SimpleNamespace(returncode=1, stderr="Conflict")) as run:
            with self.assertRaisesRegex(ApplyError, "due to a conflict"):
                client.merge_patch(target, {"metadata": {"resourceVersion": "7"}})
        self.assertEqual(run.call_count, 1)

    def test_opentelemetry_wait_discovers_child_tenant_namespace(self):
        modules = load_catalog(ROOT)
        profile = copy.deepcopy(self.profile)
        profile["configuration"]["opentelemetry"]["childTenant"] = {
            "namespace": "tenant-root", "name": "cleantracing", "create": False,
        }
        client = KubectlClient(timeout_seconds=1)
        with patch("cozy_modules.apply.kubectl_status", return_value={"modules": {"opentelemetry": {"healthy": True}}}), patch.object(
            client, "_wait_opentelemetry_child", return_value={"namespace": "tenant-cleantracing", "evidence": []}
        ) as child_wait:
            result = client.wait_module(modules["opentelemetry"], profile)
        self.assertEqual(result["child"]["namespace"], "tenant-cleantracing")
        child_wait.assert_called_once_with(profile)

    def test_opentelemetry_wait_only_checks_root_when_child_is_not_configured(self):
        modules = load_catalog(ROOT)
        profile = copy.deepcopy(self.profile)
        profile["configuration"]["opentelemetry"].pop("childTenant", None)
        client = KubectlClient(timeout_seconds=1)
        with patch("cozy_modules.apply.kubectl_status", return_value={"modules": {"opentelemetry": {"healthy": True}}}), patch.object(
            client, "_wait_opentelemetry_child"
        ) as child_wait:
            result = client.wait_module(modules["opentelemetry"], profile)
        self.assertTrue(result["healthy"])
        child_wait.assert_not_called()

    def test_conflict_retries_after_only_status_metadata_changes(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"

        class ConflictOnce(Client):
            conflicted = False

            def merge_patch(self, target, patch):
                if not self.conflicted:
                    self.conflicted = True
                    current = self.resources[self._key(target)]
                    current["status"] = {"observedGeneration": 1}
                    current["metadata"]["resourceVersion"] = "2"
                    raise ConflictError("simulated conflict")
                return super().merge_patch(target, patch)

        client = ConflictOnce(self.resources)
        result = apply_profile(ROOT, profile, execute=True, client=client)
        self.assertTrue(result["success"])
        attempts = result["applied"][0]["attempts"]
        self.assertEqual([item["outcome"] for item in attempts], ["conflict", "patched"])
        self.assertTrue(self.resources[("apps.cozystack.io/v1alpha1", "Tenant", "root", "tenant-root")]["spec"]["etcd"])

    def test_conflicts_retry_with_backoff_until_the_60_second_window(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["etcd"]["desired"] = "enabled"
        now = 0.0

        def monotonic():
            return now

        def sleep(delay):
            nonlocal now
            now += delay

        class AlwaysConflict(Client):
            def merge_patch(self, target, patch):
                current = self.resources[self._key(target)]
                current["metadata"]["resourceVersion"] = str(int(current["metadata"]["resourceVersion"]) + 1)
                raise ConflictError("simulated conflict")

        with patch("cozy_modules.apply.time.monotonic", side_effect=monotonic), patch(
            "cozy_modules.apply.time.sleep", side_effect=sleep
        ):
            result = apply_profile(ROOT, profile, execute=True, client=AlwaysConflict(self.resources))

        self.assertFalse(result["success"])
        error = result["errors"][0]
        self.assertIn("60 seconds elapsed", error["error"])
        attempts = error["attempts"]
        self.assertGreater(len(attempts), 3)
        self.assertTrue(all(item["outcome"] == "conflict" for item in attempts))
        self.assertLessEqual(now, 60.0)
        self.assertGreaterEqual(now, 59.0)

    def test_conflict_rejects_divergent_managed_spec_field(self):
        profile = copy.deepcopy(self.profile)
        for module in profile["modules"]:
            profile["modules"][module]["desired"] = "disabled"
        profile["modules"]["monitoring"]["desired"] = "enabled"
        profile["modules"]["hubble"]["desired"] = "enabled"

        class DivergentClient(Client):
            conflicted = False

            def merge_patch(self, target, patch):
                if target["name"] == "cozystack.networking" and not self.conflicted:
                    self.conflicted = True
                    current = self.resources[self._key(target)]
                    current["spec"]["components"]["cilium"]["values"]["cilium"] = {"hubble": {"enabled": False}}
                    current["metadata"]["resourceVersion"] = "2"
                    raise ConflictError("simulated conflict")
                return super().merge_patch(target, patch)

        result = apply_profile(ROOT, profile, execute=True, client=DivergentClient(self.resources))
        self.assertFalse(result["success"])
        self.assertIn("managed by this operation", result["errors"][0]["error"])
        self.assertEqual(result["errors"][0]["attempts"][0]["outcome"], "conflict")


class ParallelApplyTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(ROOT / "profiles/laboratory.json")
        for module in self.profile["modules"]:
            self.profile["modules"][module]["desired"] = "disabled"
        self.resources = dict([
            resource("apps.cozystack.io/v1alpha1", "Tenant", "root", "tenant-root", ingress=False, monitoring=False, etcd=False),
            resource("apps.cozystack.io/v1alpha1", "Monitoring", "monitoring", "tenant-root"),
            resource("cozystack.io/v1alpha1", "Package", "cozystack.cozystack-platform", None,
                     components={"platform": {"values": {"bundles": {"enabledPackages": []}}}}),
        ])

    def enable(self, *module_ids):
        for module_id in module_ids:
            self.profile["modules"][module_id]["desired"] = "enabled"
        if "opentelemetry" in module_ids:
            self.profile["configuration"]["opentelemetry"]["childTenant"] = {
                "namespace": "tenant-root", "name": "traces", "create": True,
            }

    def test_independent_modules_wait_for_readiness_at_the_same_time(self):
        import threading
        self.enable("etcd", "keda")
        together = threading.Barrier(2)

        class MeetingClient(Client):
            def wait_module(self, module, profile):
                together.wait(timeout=5)
                return super().wait_module(module, profile)

        result = apply_profile(ROOT, self.profile, execute=True, client=MeetingClient(self.resources), max_parallel=2)
        self.assertTrue(result["success"], result["errors"])
        self.assertEqual(result["readyModules"], ["etcd", "keda"])
        self.assertEqual(result["maxParallel"], 2)

    def test_max_parallel_one_applies_modules_one_by_one(self):
        import threading
        self.enable("etcd", "keda")
        together = threading.Barrier(2)

        class MeetingClient(Client):
            def wait_module(self, module, profile):
                together.wait(timeout=0.2)
                return super().wait_module(module, profile)

        result = apply_profile(ROOT, self.profile, execute=True, client=MeetingClient(self.resources), max_parallel=1)
        self.assertFalse(result["success"])
        self.assertEqual([item["kind"] for item in result["errors"]], ["module-readiness", "module-readiness"])

    def test_dependent_module_is_written_after_its_dependency_is_ready(self):
        self.enable("monitoring", "opentelemetry", "keda")
        events = []

        class RecordingClient(Client):
            def merge_patch(self, target, patch):
                events.append(("write", target["kind"], sorted(patch.get("spec", {}))))
                return super().merge_patch(target, patch)

            def wait_module(self, module, profile):
                events.append(("ready", module.id))
                return super().wait_module(module, profile)

        result = apply_profile(ROOT, self.profile, execute=True, client=RecordingClient(self.resources), max_parallel=4)
        self.assertTrue(result["success"], result["errors"])
        tracing_write = next(index for index, event in enumerate(events) if event[0] == "write" and event[1] == "Monitoring")
        self.assertLess(events.index(("ready", "monitoring")), tracing_write)
        self.assertEqual(set(result["readyModules"]), {"monitoring", "opentelemetry", "keda"})

    def platform_writes(self, client):
        return [patch_body["spec"]["components"]["platform"]["values"]["bundles"]["enabledPackages"]
                for target, patch_body in client.patches if target["name"] == "cozystack.cozystack-platform"]

    def test_packages_that_start_together_are_enabled_by_one_write(self):
        self.enable("keda", "nfs-csi")
        self.profile["configuration"]["nfs-csi"] = {"nfs": {"server": "nfs.test", "export": "/exports/test"}, "storageClass": "nfs-test"}
        client = Client(self.resources)
        result = apply_profile(ROOT, self.profile, execute=True, client=client, max_parallel=4)
        self.assertTrue(result["success"], result["errors"])
        self.assertEqual([sorted(entries) for entries in self.platform_writes(client)], [["cozystack.keda", "cozystack.nfs-driver"]])
        self.assertEqual(sorted(result["readyModules"]), ["keda", "nfs-csi"])
        states = sorted(item["state"] for item in result["applied"] if item["kind"] == "package-enable")
        self.assertEqual(states, ["applied", "in-sync"])

    def test_one_by_one_apply_keeps_one_write_per_package(self):
        self.enable("keda", "nfs-csi")
        self.profile["configuration"]["nfs-csi"] = {"nfs": {"server": "nfs.test", "export": "/exports/test"}, "storageClass": "nfs-test"}
        client = Client(self.resources)
        result = apply_profile(ROOT, self.profile, execute=True, client=client, max_parallel=1)
        self.assertTrue(result["success"], result["errors"])
        self.assertEqual(len(self.platform_writes(client)), 2)

    def test_exclusive_module_waits_alone_after_the_others(self):
        import threading
        self.enable("monitoring", "hubble", "etcd", "keda")
        self.resources.update(dict([resource("cozystack.io/v1alpha1", "Package", "cozystack.networking", None,
                                             components={"cilium": {"values": {}}})]))
        waiting = set()
        overlaps = []
        guard = threading.Lock()

        class OverlapClient(Client):
            def wait_module(self, module, profile):
                with guard:
                    waiting.add(module.id)
                    overlaps.append((module.id, sorted(waiting)))
                import time
                time.sleep(0.05)
                with guard:
                    waiting.discard(module.id)
                return super().wait_module(module, profile)

        result = apply_profile(ROOT, self.profile, execute=True, client=OverlapClient(self.resources), max_parallel=4)
        self.assertTrue(result["success"], result["errors"])
        self.assertEqual(overlaps[-1], ("hubble", ["hubble"]))
        self.assertTrue(all("hubble" not in together for module_id, together in overlaps if module_id != "hubble"))

    def test_manager_dependencies_take_the_first_free_slots(self):
        self.enable("etcd", "gateway", "keycloak")

        class SlowClient(Client):
            def wait_module(self, module, profile):
                import time
                time.sleep(0.1)
                return super().wait_module(module, profile)

        result = apply_profile(ROOT, self.profile, execute=True, client=SlowClient(self.resources), max_parallel=2)
        self.assertTrue(result["success"], result["errors"])
        started = {item["module"]: item["startedAtSeconds"] for item in result["timings"]}
        self.assertLess(started["keycloak"], 0.09)
        self.assertLess(started["etcd"], 0.09)
        self.assertGreaterEqual(started["gateway"], 0.09)

    def test_start_order_ranks_manager_dependencies_then_most_awaited_modules(self):
        from cozy_modules.apply import start_order
        from cozy_modules.catalog import dependency_order, load_catalog
        modules = load_catalog(ROOT)
        ordered = dependency_order(modules, ["ingress", "monitoring", "etcd", "seaweedfs", "nfs-csi", "velero",
                                             "gateway", "hubble", "keycloak", "opentelemetry", "keda"])
        ranked = start_order(modules, ordered)
        self.assertEqual(ranked[:4], ["ingress", "keycloak", "monitoring", "seaweedfs"])
        self.assertEqual(ranked[4:], [module_id for module_id in ordered if module_id not in ranked[:4]])

    def test_seaweedfs_starts_without_waiting_for_monitoring(self):
        from cozy_modules.catalog import load_catalog
        self.assertEqual(list(load_catalog(ROOT)["seaweedfs"].dependencies), ["ingress"])

    def test_execute_reports_when_each_module_started_and_became_ready(self):
        self.enable("etcd", "keda")
        result = apply_profile(ROOT, self.profile, execute=True, client=Client(self.resources))
        self.assertEqual([item["module"] for item in result["timings"]], ["etcd", "keda"])
        for item in result["timings"]:
            self.assertLessEqual(item["startedAtSeconds"], item["operationsDoneAtSeconds"])
            self.assertLessEqual(item["operationsDoneAtSeconds"], item["readyAtSeconds"])

    def test_dry_run_keeps_its_output_shape(self):
        self.enable("etcd")
        result = apply_profile(ROOT, self.profile, client=Client(self.resources))
        self.assertNotIn("timings", result)
        self.assertNotIn("maxParallel", result)

    def test_failed_dependency_still_blocks_its_dependent(self):
        self.enable("monitoring", "opentelemetry")

        class FailingMonitoring(Client):
            def wait_module(self, module, profile):
                if module.id == "monitoring":
                    raise ApplyError("monitoring did not become Ready")
                return super().wait_module(module, profile)

        result = apply_profile(ROOT, self.profile, execute=True, client=FailingMonitoring(self.resources), max_parallel=4)
        self.assertEqual(result["failedModules"], ["monitoring", "opentelemetry"])
        self.assertEqual(result["readyModules"], [])


if __name__ == "__main__":
    unittest.main()
