from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import unittest

from cozy_modules.catalog import load_catalog, load_profile
from cozy_modules.recipes import load_recipes, render_recipe, validate_recipes


ROOT = Path(__file__).resolve().parents[1]


class RecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.modules = load_catalog(ROOT)
        cls.laboratory = load_profile(ROOT / "profiles" / "laboratory.json")
        cls.production = load_profile(ROOT / "profiles" / "production.json")

    def test_every_catalog_module_has_one_versioned_recipe(self) -> None:
        recipes = load_recipes(ROOT)
        self.assertEqual(set(recipes), set(self.modules))
        self.assertEqual(validate_recipes(ROOT, self.modules, self.laboratory), [])
        self.assertEqual(validate_recipes(ROOT, self.modules, self.production), [])

    def test_native_laboratory_recipe_renders_a_safe_tenant_patch(self) -> None:
        rendered = render_recipe(ROOT, "etcd", self.laboratory)
        self.assertEqual(rendered["state"], "ready")
        self.assertEqual(rendered["operations"][0]["kind"], "tenant-merge-patch")
        self.assertEqual(rendered["operations"][0]["mergePatch"], {"spec": {"etcd": True}})
        self.assertEqual(rendered["operations"][0]["apply"], "coordinator-window")

    def test_rendered_operations_do_not_retain_pseudo_from_keys(self) -> None:
        rendered = render_recipe(ROOT, "hubble", self.laboratory)
        operation = rendered["operations"][0]
        self.assertEqual(operation["target"]["apiVersion"], "cozystack.io/v1alpha1")
        self.assertEqual(
            operation["mergePatch"]["spec"]["components"]["cilium"]["values"]["cilium"]
            ["hubble"]["peerService"]["clusterDomain"],
            "cozy.local",
        )
        self.assertFalse(any(key.endswith("From") for key in _keys(operation)))

    def test_all_laboratory_operations_are_fully_resolved(self) -> None:
        for module_id in self.modules:
            with self.subTest(module_id=module_id):
                rendered = render_recipe(ROOT, module_id, self.laboratory)
                self.assertFalse(any(key.endswith("From") for key in _keys(rendered["operations"])))

    def test_storage_templates_resolve_without_secret_values(self) -> None:
        rendered = render_recipe(ROOT, "velero", self.laboratory)
        template = rendered["operations"][1]["manifest"]
        self.assertEqual(template["kind"], "BackupStorageLocation")
        self.assertEqual(template["spec"]["credential"]["name"], "cozy-backups-creds")
        self.assertNotIn("data", template)
        self.assertFalse(any(key.endswith("From") for key in _keys(template)))

    def test_opentelemetry_renders_complete_cluster_trace_storage(self) -> None:
        profile = deepcopy(self.laboratory)
        profile["configuration"]["opentelemetry"]["childTenant"] = {
            "namespace": "tenant-tracing",
            "name": "tracing",
            "create": False,
        }
        rendered = render_recipe(ROOT, "opentelemetry", profile)
        monitoring = next(operation for operation in rendered["operations"] if operation["kind"] == "monitoring-merge-patch")
        storage = monitoring["mergePatch"]["spec"]["tracingStorages"]
        self.assertEqual(storage, [{
            "name": "generic",
            "mode": "cluster",
            "retentionPeriod": "14d",
            "storage": "5Gi",
            "storageClassName": "replicated",
        }])
        self.assertNotIn("size", storage[0])

    def test_opentelemetry_root_only_profile_omits_child_tenant_operations(self) -> None:
        profile = deepcopy(self.laboratory)
        profile["modules"]["opentelemetry"]["desired"] = "enabled"
        profile["configuration"]["opentelemetry"].pop("childTenant", None)

        rendered = render_recipe(ROOT, "opentelemetry", profile)

        self.assertEqual(rendered["state"], "ready")
        self.assertEqual([operation["kind"] for operation in rendered["operations"]], ["monitoring-merge-patch"])

    def test_environment_owned_inputs_block_without_rendering_operations(self) -> None:
        for module_id in ("nfs-csi", "opentelemetry"):
            with self.subTest(module_id=module_id):
                rendered = render_recipe(ROOT, module_id, self.laboratory)
                self.assertEqual(rendered["state"], "blocked")
                self.assertEqual(rendered["operations"], [])
                self.assertTrue(rendered["blockers"])

    def test_production_placeholders_are_render_blockers(self) -> None:
        rendered = render_recipe(ROOT, "keycloak", self.production)
        self.assertEqual(rendered["state"], "blocked")
        self.assertIn("set configuration.keycloak.oidc.issuer", rendered["blockers"])
        self.assertEqual(rendered["operations"], [])

    def test_gpu_variant_must_be_one_explicit_supported_mode(self) -> None:
        profile = deepcopy(self.laboratory)
        profile["modules"]["nvidia-gpu-operator"]["desired"] = "enabled"
        profile["configuration"]["nvidia-gpu-operator"] = {
            "variant": "unsupported",
            "nodeSelector": "gpu.example.invalid/host=one",
            "gpuOwnershipRef": "private://assets/gpu-host-one",
        }
        rendered = render_recipe(ROOT, "nvidia-gpu-operator", profile)
        self.assertEqual(rendered["state"], "blocked")
        self.assertEqual(rendered["operations"], [])
        self.assertIn("must be one of default, vgpu, container", rendered["blockers"][0])

    def test_same_host_gpu_paths_are_rejected(self) -> None:
        profile = deepcopy(self.production)
        for module_id, config in {
            "cozystack-baremetal": {
                "gpuHostInventoryRef": "private://assets/a",
                "ownershipMode": "default",
                "maintenanceWindowRef": "private://windows/a",
            },
            "ubuntu": {
                "hostInventoryRef": "private://assets/a",
                "mode": "inference-endpoint",
                "networkPolicyRef": "private://network/b",
            },
        }.items():
            profile["configuration"][module_id] = config
        errors = validate_recipes(ROOT, self.modules, profile)
        self.assertIn(
            "profile: conflicting local GPU ownership for private://assets/a: cozystack-baremetal=default, ubuntu=inference-endpoint",
            errors,
        )

    def test_distinct_host_gpu_paths_are_allowed(self) -> None:
        profile = deepcopy(self.production)
        profile["configuration"]["cozystack-baremetal"] = {
            "gpuHostInventoryRef": "private://assets/a",
            "ownershipMode": "default",
            "maintenanceWindowRef": "private://windows/a",
        }
        profile["configuration"]["ubuntu"] = {
            "hostInventoryRef": "private://assets/b",
            "mode": "inference-endpoint",
            "networkPolicyRef": "private://network/b",
        }
        errors = validate_recipes(ROOT, self.modules, profile)
        self.assertFalse(any("local GPU ownership" in error for error in errors))

    def test_hami_rejects_a_non_default_operator_variant(self) -> None:
        profile = deepcopy(self.laboratory)
        profile["modules"]["hami"]["desired"] = "enabled"
        profile["modules"]["nvidia-gpu-operator"]["desired"] = "enabled"
        profile["configuration"]["nvidia-gpu-operator"] = {
            "variant": "container",
            "nodeSelector": "gpu.example.invalid/host=one",
            "gpuOwnershipRef": "private://assets/gpu-host-one",
        }
        rendered = render_recipe(ROOT, "hami", profile)
        self.assertEqual(rendered["state"], "blocked")
        self.assertIn("profile: HAMi requires nvidia-gpu-operator variant default", rendered["blockers"])

    def test_direct_render_blocks_unknown_and_wrong_typed_configuration(self) -> None:
        profile = deepcopy(self.laboratory)
        profile["configuration"]["hubble"] = {
            "clusterDomain": "cozy.local",
            "metrics": ["dns", 1],
            "privacyReview": "lab",
            "unknown": "nope",
        }
        rendered = render_recipe(ROOT, "hubble", profile)
        self.assertEqual(rendered["state"], "blocked")
        self.assertIn("profile: configuration.hubble.unknown is not declared by the recipe", rendered["blockers"])
        self.assertIn("profile: configuration.hubble.metrics must contain non-empty strings", rendered["blockers"])
        self.assertEqual(rendered["operations"], [])

    def test_adopted_and_external_recipes_do_not_claim_installation(self) -> None:
        self.assertEqual(render_recipe(ROOT, "knative", self.laboratory)["state"], "adopted")
        self.assertEqual(render_recipe(ROOT, "vast-ai", self.laboratory)["state"], "manual")
        self.assertEqual(
            render_recipe(ROOT, "vast-ai", self.laboratory)["operations"][0]["kind"],
            "external-runbook",
        )


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


if __name__ == "__main__":
    unittest.main()
