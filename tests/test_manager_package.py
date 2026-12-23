from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).parents[1]
spec = spec_from_file_location("stage_package", ROOT / "scripts/stage-package.py")
stage_package = module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(stage_package)


class ManagerPackageTests(unittest.TestCase):
    def test_manager_image_is_built_for_offline_startup(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("COPY --from=kubectl /usr/local/bin/kubectl", dockerfile)
        self.assertIn("--require-hashes -r /tmp/requirements.lock", dockerfile)
        self.assertNotIn("urllib.request", dockerfile)

    def test_chart_uses_sidecar_auth_and_digest_pins(self):
        manager = (ROOT / "packages/manager/templates/manager.yaml").read_text()
        auth = (ROOT / "packages/manager/templates/auth.yaml").read_text()
        network_policy = (ROOT / "packages/manager/templates/networkpolicy.yaml").read_text()
        values = (ROOT / "packages/manager/values.yaml").read_text()
        self.assertIn("COZY_MODULES_BIND", manager)
        self.assertIn("127.0.0.1", manager)
        self.assertIn("name: oauth2-proxy", manager)
        self.assertIn("app: cozy-modules-manager", manager)
        self.assertIn("targetPort: {{ if .Values.auth.proxy.enabled }}http", manager)
        self.assertIn("@sha256:", manager)
        self.assertIn("directAccess: false", auth)
        self.assertNotIn("Basic", auth)
        self.assertIn("kind: CiliumNetworkPolicy", network_policy)
        self.assertIn("cozy-modules-manager-ingress-egress", network_policy)
        self.assertIn("networkPolicy.cilium.namespace", network_policy)
        self.assertIn("ghcr.io/homelab-lm/cozy-modules-manager@sha256:", values)
        self.assertNotIn("cozy-vlab-dell", values)

    def test_emergency_manager_is_disabled_by_default(self):
        values = (ROOT / "packages/manager/values.yaml").read_text()
        template = (ROOT / "packages/manager/templates/emergency.yaml").read_text()
        self.assertIn("emergency:\n    enabled: false", values)
        self.assertIn("{{- if .Values.auth.emergency.enabled }}", template)

    def test_delivery_profile_does_not_pin_a_laboratory_node(self):
        profile = (ROOT / "profiles/delivery/manager-laboratory.json").read_text()
        self.assertIn('"nodeSelector": {}', profile)
        self.assertNotIn("registry-miguel", profile)
        self.assertFalse((ROOT / "profiles/delivery/manager-ingress-policy.yaml").exists())

    def test_release_workflow_publishes_tagged_manager_images(self):
        workflow = (ROOT / ".github/workflows/release-image.yml").read_text()
        self.assertIn('tags: ["manager-v*"]', workflow)
        self.assertIn("push: ${{ github.event_name == 'push' || inputs.publish }}", workflow)
        self.assertIn("packages: write", workflow)
        self.assertIn('cozypkg" push "oci://ghcr.io/homelab-lm/cozy-modules:$RELEASE_TAG"', workflow)
        self.assertIn("package_artifact=ghcr.io/homelab-lm/cozy-modules@", workflow)
        self.assertIn("manager_image_digest: ${{ steps.image.outputs.digest }}", workflow)
        self.assertIn('--manager-image-digest "$MANAGER_IMAGE_DIGEST"', workflow)

    def test_chart_mounts_the_same_profile_used_for_delivery(self):
        values = (ROOT / "packages/manager/values-ci.yaml").read_text()
        manager = (ROOT / "packages/manager/templates/manager.yaml").read_text()
        emergency = (ROOT / "packages/manager/templates/emergency.yaml").read_text()
        profile = (ROOT / "packages/manager/templates/profile.yaml").read_text()
        self.assertIn("profileData:", values)
        self.assertIn("mountPath: {{ printf \"/app/profiles/%s.json\" .Values.manager.profile", manager)
        self.assertIn("mountPath: {{ printf \"/app/profiles/%s.json\" .Values.manager.profile", emergency)
        self.assertIn("profile.json", profile)

    def test_chart_can_reconcile_a_secret_backed_bootstrap_user(self):
        template = (ROOT / "packages/manager/templates/bootstrap-user.yaml").read_text()
        self.assertIn("kind: KeycloakRealmUser", template)
        self.assertIn("kind: {{ $user.realmRef.kind", template)
        self.assertIn("name: {{ $user.realmRef.name", template)
        self.assertIn("passwordSecret:", template)
        self.assertIn("temporary: false", template)

    def test_staging_keeps_chart_and_catalog_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            release = stage_package.stage(Path(directory) / "release")
            self.assertTrue((release / "packages/manager/Chart.yaml").is_file())
            self.assertTrue((release / "catalog/core/etcd/module.json").is_file())
            self.assertFalse((release / "packages/manager/bundle").exists())

    def test_staging_pins_the_built_manager_image_digest(self):
        digest = "sha256:" + "b" * 64
        with tempfile.TemporaryDirectory() as directory:
            release = stage_package.stage(Path(directory) / "release", digest)
            values = (release / "packages/manager/values.yaml").read_text()
            self.assertIn(f"ghcr.io/homelab-lm/cozy-modules-manager@{digest}", values)
            profile = (release / "catalog/profiles/acceptance/core.json").read_text()
            self.assertIn(f"ghcr.io/homelab-lm/cozy-modules-manager@{digest}", profile)


if __name__ == "__main__":
    unittest.main()
