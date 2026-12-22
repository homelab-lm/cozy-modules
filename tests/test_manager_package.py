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
        self.assertIn("COZY_MODULES_BIND", manager)
        self.assertIn("127.0.0.1", manager)
        self.assertIn("name: oauth2-proxy", manager)
        self.assertIn("app: cozy-modules-manager", manager)
        self.assertIn("targetPort: {{ if .Values.auth.proxy.enabled }}http", manager)
        self.assertIn("@sha256:", manager)
        self.assertIn("directAccess: false", auth)
        self.assertNotIn("Basic", auth)

    def test_staging_keeps_chart_and_catalog_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            release = stage_package.stage(Path(directory) / "release")
            self.assertTrue((release / "packages/manager/Chart.yaml").is_file())
            self.assertTrue((release / "catalog/core/etcd/module.json").is_file())
            self.assertFalse((release / "packages/manager/bundle").exists())


if __name__ == "__main__":
    unittest.main()
