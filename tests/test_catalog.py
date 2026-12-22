from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from cozy_modules.catalog import CatalogError, Module, dependency_order, kubectl_status, load_catalog, load_profile, profile_plan, read_status_snapshot, status_report, validate_catalog, validate_module


ROOT = Path(__file__).parent / "fixtures"


class CatalogTests(unittest.TestCase):
    def test_valid_catalog_and_profile(self) -> None:
        modules = validate_catalog(ROOT / "catalog", ROOT / "laboratory.json")
        self.assertEqual(set(modules), {"root-service", "backup-service"})

    def test_structured_verification_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "core" / "sample"
            target.mkdir(parents=True)
            (target / "module.json").write_text(json.dumps({
                "id": "structured", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package"}, "dependencies": [],
                "description": "test", "source": {},
                "verification": {"readiness": "Package Ready", "functional": "Smoke test"},
            }))
            self.assertIn("structured", validate_catalog(root))

    def test_root_catalog_ignores_test_fixtures(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "tests" / "fixtures" / "core" / "sample"
            fixture.mkdir(parents=True)
            (fixture / "module.json").write_text(json.dumps({
                "id": "fixture", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
            }))
            self.assertEqual(validate_catalog(root), {})

    def test_dependency_order_places_dependency_first(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        self.assertEqual(dependency_order(modules, ["backup-service"]), ["root-service", "backup-service"])

    def test_plan_never_applies_changes(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        plan = profile_plan(modules, load_profile(ROOT / "laboratory.json"), "enable")
        self.assertFalse(plan["safeToApply"])
        self.assertEqual([item["id"] for item in plan["changes"]], ["root-service", "backup-service"])
        self.assertIn("does not execute", plan["note"])

    def test_enable_blocks_explicitly_disabled_dependency(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        profile = {"id": "blocked-enable", "modules": {"root-service": {"desired": "disabled"}, "backup-service": {"desired": "enabled"}}}
        plan = profile_plan(modules, profile, "enable")
        self.assertFalse(plan["safeToApply"])
        self.assertIn("root-service", plan["blockers"][0])

    def test_disable_blocks_enabled_dependent(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        profile = {"id": "disable-root", "modules": {"root-service": {"desired": "disabled"}, "backup-service": {"desired": "enabled"}}}
        plan = profile_plan(modules, profile, "disable")
        self.assertFalse(plan["safeToApply"])
        self.assertIn("backup-service", plan["blockers"][0])

    def test_disable_never_includes_dependencies(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        profile = {"id": "disable-backup", "modules": {"root-service": {"desired": "enabled"}, "backup-service": {"desired": "disabled"}}}
        plan = profile_plan(modules, profile, "disable")
        self.assertEqual([item["id"] for item in plan["changes"]], ["backup-service"])

    def test_status_report_keeps_observed_evidence(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        report = status_report(modules, read_status_snapshot(ROOT / "status.json"))
        root = next(item for item in report if item["id"] == "root-service")
        self.assertEqual(root["evidence"], "tenant module Ready")

    def test_unknown_dependency_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "core" / "bad" / "module.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({
                "id": "bad", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package"}, "dependencies": ["missing"],
                "description": "test", "source": {}, "verification": "test"
            }))
            with self.assertRaisesRegex(CatalogError, "unknown dependency"):
                validate_catalog(Path(directory))

    def test_cycle_is_rejected_during_planning(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for module_id, dependency in (("first", "second"), ("second", "first")):
                target = root / "core" / module_id
                target.mkdir(parents=True)
                (target / "module.json").write_text(json.dumps({
                    "id": module_id, "category": "test", "scope": "platform",
                    "activation": {"kind": "platform-package"}, "dependencies": [dependency],
                    "description": "test", "source": {}, "verification": "test"
                }))
            with self.assertRaisesRegex(CatalogError, "Dependency cycle"):
                validate_catalog(root)

    def test_live_status_rejects_secret_probes(self) -> None:
        module = Module(
            data={
                "id": "bad-probe", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
                "statusProbe": {"kind": "secret", "name": "never-read"},
            },
            path=Path("module.json"),
        )
        with patch("cozy_modules.catalog.subprocess.run") as run:
            self.assertIn("statusProbe kind", validate_module(module.data, module.path)[0])
            result = kubectl_status({module.id: module})
        run.assert_not_called()
        self.assertEqual(result["modules"][module.id]["state"], "invalid-probe")

    def test_status_probe_accepts_dotted_kubernetes_resource_names(self) -> None:
        for kind, name in (("package", "cozystack.keda"), ("csi-driver", "linstor.csi.linbit.com")):
            data = {
                "id": kind, "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
                "statusProbe": {"kind": kind, "name": name},
            }
            self.assertEqual(validate_module(data, Path("module.json")), [])

    def test_status_probe_rejects_invalid_subdomain_and_namespace(self) -> None:
        for name in ("cozystack..keda", "cozystack/keda", ".cozystack", "cozystack."):
            data = {
                "id": "bad-name", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
                "statusProbe": {"kind": "package", "name": name},
            }
            self.assertIn("DNS subdomain", validate_module(data, Path("module.json"))[0])
        data["statusProbe"] = {"kind": "package", "name": "cozystack.keda", "namespace": "tenant.root"}
        self.assertIn("DNS label", validate_module(data, Path("module.json"))[0])

    def test_platform_package_gets_a_default_probe(self) -> None:
        module = Module(
            data={
                "id": "package", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package", "packages": ["cozystack.keda"]},
                "dependencies": [], "description": "test", "source": {}, "verification": "test",
            },
            path=Path("module.json"),
        )
        with patch("cozy_modules.catalog.subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = "Error from server (Forbidden)"
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "error")

    def test_descriptive_status_probe_is_manual(self) -> None:
        module = Module(
            data={
                "id": "manual", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-value"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
                "statusProbe": {"resources": ["Cilium ConfigMap"], "readyConditions": ["Hubble Relay Ready"]},
            },
            path=Path("module.json"),
        )
        self.assertEqual(validate_module(module.data, module.path), [])
        self.assertEqual(kubectl_status({module.id: module})["modules"][module.id]["state"], "manual-probe")

    def test_tenant_flag_needs_ready_generated_module(self) -> None:
        module = Module(
            data={
                "id": "etcd", "category": "test", "scope": "tenant",
                "activation": {"kind": "tenant-flag", "field": "etcd"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
            },
            path=Path("module.json"),
        )
        tenant = SimpleNamespace(returncode=0, stdout=json.dumps({"spec": {"etcd": True}}))
        tenant_module = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "Ready", "status": "True"}]}}))
        with patch("cozy_modules.catalog.subprocess.run", side_effect=[tenant, tenant_module]):
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "enabled")
        self.assertTrue(result["modules"][module.id]["healthy"])

    def test_computeplane_workloads_ready_is_required_for_health(self) -> None:
        module = Module(
            data={
                "id": "computeplane", "category": "test", "scope": "tenant",
                "activation": {"kind": "tenant-flag", "field": "computeplane"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
                "statusProbe": {"resources": [
                    {"kind": "tenant", "namespace": "tenant-root", "name": "root", "field": "computeplane"},
                    {"kind": "tenant-module", "namespace": "tenant-root", "name": "computeplane", "condition": "Ready"},
                    {"kind": "computeplane", "namespace": "tenant-root", "name": "computeplane", "condition": "WorkloadsReady"},
                ]},
            },
            path=Path("module.json"),
        )
        tenant = SimpleNamespace(returncode=0, stdout=json.dumps({"spec": {"computeplane": True}}))
        tenant_module = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "Ready", "status": "True"}]}}))
        computeplane = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "WorkloadsReady", "status": "False"}]}}))
        with patch("cozy_modules.catalog.subprocess.run", side_effect=[tenant, tenant_module, computeplane]):
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "enabled")
        self.assertFalse(result["modules"][module.id]["healthy"])

    def test_computeplane_requires_deployment_and_nested_release_readiness(self) -> None:
        module = load_catalog(Path(__file__).parents[1])["computeplane"]
        tenant = SimpleNamespace(returncode=0, stdout=json.dumps({"spec": {"computeplane": True}}))
        tenant_module = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "Ready", "status": "True"}]}}))
        computeplane = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "WorkloadsReady", "status": "True"}]}}))
        deployment = SimpleNamespace(returncode=0, stdout=json.dumps({"spec": {"replicas": 5}, "status": {"availableReplicas": 4}}))
        nested_release = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "Ready", "status": "False"}]}}))
        with patch("cozy_modules.catalog.subprocess.run", side_effect=[tenant, tenant_module, computeplane, deployment, nested_release]):
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "enabled")
        self.assertFalse(result["modules"][module.id]["healthy"])

    def test_keda_requires_package_release_and_operator_readiness(self) -> None:
        module = load_catalog(Path(__file__).parents[1])["keda"]
        package = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "Ready", "status": "True"}]}}))
        release = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": [{"type": "Ready", "status": "True"}]}}))
        operator = SimpleNamespace(returncode=0, stdout=json.dumps({"spec": {"replicas": 1}, "status": {"availableReplicas": 0}}))
        with patch("cozy_modules.catalog.subprocess.run", side_effect=[package, release, operator]):
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "present")
        self.assertFalse(result["modules"][module.id]["healthy"])

    def test_disabled_tenant_flag_does_not_read_missing_module(self) -> None:
        module = Module(
            data={
                "id": "etcd", "category": "test", "scope": "tenant",
                "activation": {"kind": "tenant-flag", "field": "etcd"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
            },
            path=Path("module.json"),
        )
        tenant = SimpleNamespace(returncode=0, stdout=json.dumps({"spec": {"etcd": False}}))
        with patch("cozy_modules.catalog.subprocess.run", return_value=tenant) as run:
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "disabled")
        self.assertIsNone(result["modules"][module.id]["healthy"])
        self.assertEqual(run.call_count, 1)

    def test_tenant_read_failure_never_reports_enabled(self) -> None:
        module = Module(
            data={
                "id": "etcd", "category": "test", "scope": "tenant",
                "activation": {"kind": "tenant-flag", "field": "etcd"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
            },
            path=Path("module.json"),
        )
        failed = SimpleNamespace(returncode=1, stderr="Error from server (Forbidden)")
        with patch("cozy_modules.catalog.subprocess.run", return_value=failed) as run:
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "error")
        self.assertIsNone(result["modules"][module.id]["healthy"])
        self.assertEqual(run.call_count, 1)

    def test_resource_existence_and_readiness_are_distinct(self) -> None:
        module = Module(
            data={
                "id": "package", "category": "test", "scope": "platform",
                "activation": {"kind": "platform-package"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
                "statusProbe": {"kind": "package", "name": "cozystack.example"},
            },
            path=Path("module.json"),
        )
        present = SimpleNamespace(returncode=0, stdout=json.dumps({"status": {"conditions": []}}))
        with patch("cozy_modules.catalog.subprocess.run", return_value=present):
            result = kubectl_status({module.id: module})
        self.assertEqual(result["modules"][module.id]["state"], "present")
        self.assertIsNone(result["modules"][module.id]["healthy"])

    def test_deployment_available_falls_back_to_replica_counts(self) -> None:
        module = Module(
            data={
                "id": "controller", "category": "test", "scope": "platform",
                "activation": {"kind": "adopted"}, "dependencies": [],
                "description": "test", "source": {}, "verification": "test",
                "statusProbe": {"kind": "deployment", "namespace": "system", "name": "controller", "condition": "Available"},
            },
            path=Path("module.json"),
        )
        resource = SimpleNamespace(returncode=0, stdout=json.dumps({"spec": {"replicas": 1}, "status": {"availableReplicas": 1}}))
        with patch("cozy_modules.catalog.subprocess.run", return_value=resource):
            result = kubectl_status({module.id: module})
        self.assertTrue(result["modules"][module.id]["healthy"])

    def test_snapshot_plan_reports_noop_drift_unknown_and_error(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        profile = load_profile(ROOT / "laboratory.json")
        snapshot = {
            "modules": {
                "root-service": {"state": "enabled", "healthy": True},
                "backup-service": {"state": "disabled", "healthy": None},
            }
        }
        plan = profile_plan(modules, profile, "enable", snapshot)
        targets = {item["id"]: item for item in plan["targets"]}
        self.assertEqual(plan["mode"], "snapshot-observation")
        self.assertEqual(targets["root-service"]["decision"], "no-op")
        self.assertEqual(targets["backup-service"]["decision"], "actionable")
        self.assertEqual(targets["backup-service"]["observation"], "drift")
        unknown = profile_plan(modules, profile, "enable", {"modules": {"root-service": {"state": "unknown"}}})
        self.assertEqual(next(item for item in unknown["targets"] if item["id"] == "root-service")["decision"], "blocked")
        failed = profile_plan(modules, profile, "enable", {"modules": {"root-service": {"state": "error"}}})
        self.assertEqual(next(item for item in failed["targets"] if item["id"] == "root-service")["observation"], "error")

    def test_offline_plan_is_explicitly_not_live(self) -> None:
        modules = validate_catalog(ROOT / "catalog")
        plan = profile_plan(modules, load_profile(ROOT / "laboratory.json"), "enable")
        self.assertFalse(plan["live"])
        self.assertEqual(plan["mode"], "offline-proposal")
        self.assertIn("not live state", plan["note"])

    def test_external_and_adopted_targets_are_manual(self) -> None:
        modules = {
            "external": Module(
                {"id": "external", "scope": "external", "activation": {"kind": "external"}, "dependencies": [], "verification": "test"},
                Path("external.json"),
            ),
            "adopted": Module(
                {"id": "adopted", "scope": "platform", "activation": {"kind": "adopted"}, "dependencies": [], "verification": "test"},
                Path("adopted.json"),
            ),
        }
        profile = {"id": "manual", "modules": {"external": {"desired": "enabled"}, "adopted": {"desired": "enabled"}}}
        plan = profile_plan(modules, profile, "enable", {"modules": {}})
        self.assertFalse(plan["safeToApply"])
        self.assertEqual({item["decision"] for item in plan["targets"]}, {"manual"})

    def test_repository_catalog_reconciles_all_module_evidence(self) -> None:
        root = Path(__file__).resolve().parents[1]
        modules = validate_catalog(root)
        self.assertEqual(len(modules), 22)
        evidence = json.loads((root / "verification.json").read_text())["modules"]
        self.assertEqual(set(modules), set(evidence))


if __name__ == "__main__":
    unittest.main()
