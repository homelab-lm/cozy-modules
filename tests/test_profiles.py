from __future__ import annotations

from pathlib import Path
import unittest

from cozy_modules.catalog import load_profile


ROOT = Path(__file__).resolve().parents[1]
MODULE_IDS = {
    "ingress", "monitoring", "etcd", "computeplane", "seaweedfs", "nfs-csi",
    "velero", "gateway", "hubble", "keycloak", "opentelemetry", "keda",
    "knative", "kserve", "bootbox", "nvidia-gpu-operator", "hami",
    "vast-ai", "runpod", "cozystack-baremetal", "ubuntu", "proxmox",
}
LAB_DISABLED = {
    "bootbox", "nvidia-gpu-operator", "hami", "cozystack-baremetal", "ubuntu", "proxmox",
}


class ProfileCoverageTests(unittest.TestCase):
    def test_profiles_cover_all_modules_and_provider_paths(self) -> None:
        for name in ("laboratory", "production"):
            profile = load_profile(ROOT / "profiles" / f"{name}.json")
            self.assertEqual(set(profile["modules"]), MODULE_IDS)
            self.assertFalse(profile["deploymentPolicy"]["automaticApply"])

    def test_laboratory_defers_hardware_dependent_paths(self) -> None:
        profile = load_profile(ROOT / "profiles" / "laboratory.json")
        deferred = {
            module_id
            for module_id, settings in profile["modules"].items()
            if settings["desired"] == "disabled"
        }
        self.assertEqual(deferred, LAB_DISABLED)
        self.assertEqual(profile["modules"]["vast-ai"]["desired"], "enabled")
        self.assertEqual(profile["modules"]["runpod"]["desired"], "enabled")

    def test_production_requires_explicit_environment_configuration(self) -> None:
        profile = load_profile(ROOT / "profiles" / "production.json")
        requirements = profile["deploymentPolicy"]["requiredConfiguration"]
        self.assertGreaterEqual(len(requirements), 5)
        self.assertTrue(all(profile["modules"][module_id]["desired"] == "enabled" for module_id in MODULE_IDS))


if __name__ == "__main__":
    unittest.main()
