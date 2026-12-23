from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from cozy_modules.catalog import load_profile
from cozy_modules.preflight import PreflightError, preflight


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "profiles" / "laboratory.json"
DELIVERY = ROOT / "profiles" / "delivery" / "manager-laboratory.json"


class PreflightTests(TestCase):
    def test_internal_keycloak_service_can_use_http(self):
        from cozy_modules.preflight import _valid_endpoint

        service = "http://keycloak-http.cozy-keycloak.svc:8080/realms/cozy"
        self.assertTrue(_valid_endpoint(service, internal=True))
        self.assertFalse(_valid_endpoint(service))
        self.assertFalse(_valid_endpoint("http://example.com/realms/cozy", internal=True))

    def setUp(self) -> None:
        self.profile = load_profile(PROFILE)
        self.delivery = __import__("json").loads(DELIVERY.read_text())
        self.delivery["manager"]["namespace"] = "cozy-modules-system"
        self.delivery["manager"]["image"] = "registry.example.test/cozy-modules@sha256:" + "a" * 64
        self.delivery["manager"]["imagePullSecrets"] = [{"name": "cozy-modules-registry-pull"}]
        self.delivery["ingress"]["host"] = "modules.example.test"
        self.delivery["ingress"]["tlsSecretName"] = "modules-tls"
        self.delivery["auth"]["proxy"]["issuerURL"] = "https://keycloak.example.test/realms/cozy"
        self.delivery["auth"]["proxy"]["internalIssuerURL"] = "https://keycloak.internal.test/realms/cozy"
        self.delivery["package"] = {
            "reference": "oci://ghcr.io/homelab-lm/cozy-modules@sha256:" + "b" * 64,
            "pullSecretName": "cozy-modules-ghcr",
        }

    def _write_profile(self, directory: Path, profile: dict) -> Path:
        target = directory / "profile.json"
        target.write_text(__import__("json").dumps(profile))
        return target

    def _write_delivery(self, directory: Path, delivery: dict | None = None) -> Path:
        target = directory / "delivery.json"
        target.write_text(__import__("json").dumps(delivery or self.delivery))
        return target

    def _preflight(self, *arguments):
        return preflight(*arguments, verify_foundation=False)

    def test_only_selected_modules_are_checked_for_required_markers(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {"ingress": profile["configuration"]["ingress"]}
        with self.subTest("all Secret metadata exists"):
            with patch("cozy_modules.preflight.secret_exists", return_value=True), patch(
                "cozy_modules.preflight.secret_key_exists", return_value=True
            ), patch("cozy_modules.preflight.secret_type_matches", return_value=True):
                import tempfile

                with tempfile.TemporaryDirectory() as temporary:
                    result = self._preflight(ROOT, self._write_profile(Path(temporary), profile), self._write_delivery(Path(temporary)))
        self.assertEqual(result["selectedModules"], ["ingress"])
        self.assertEqual(
            [item["name"] for item in result["secretReferences"]],
            ["cozy-modules-admin", "cozy-modules-oauth2-proxy", "cozy-modules-oidc-client", "cozy-modules-registry-pull", "modules-tls", "cozy-modules-ghcr"],
        )

    def test_missing_secret_reports_namespace_and_name_without_reading_values(self) -> None:
        profile = deepcopy(self.profile)
        selected = ("ingress", "monitoring", "seaweedfs", "velero")
        profile["modules"] = {module_id: {"desired": "enabled"} for module_id in selected}
        profile["configuration"] = {module_id: profile["configuration"][module_id] for module_id in selected}
        with patch("cozy_modules.preflight.secret_exists", side_effect=lambda ref, _: ref["name"] != "cozy-backups-creds"), patch(
            "cozy_modules.preflight.secret_key_exists", return_value=True
        ), patch("cozy_modules.preflight.secret_type_matches", return_value=True):
            import tempfile

            with tempfile.TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(PreflightError, "missing Secret cozy-velero/cozy-backups-creds"):
                    self._preflight(ROOT, self._write_profile(Path(temporary), profile), self._write_delivery(Path(temporary)))

    def test_required_marker_fails_before_any_secret_query(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {
            "ingress": {"tenant": {"namespace": "<required:root namespace>", "name": "root"}}
        }
        with patch("cozy_modules.preflight.secret_exists") as exists:
            import tempfile

            with tempfile.TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(PreflightError, "set configuration.ingress.tenant.namespace"):
                    self._preflight(ROOT, self._write_profile(Path(temporary), profile), self._write_delivery(Path(temporary)))
        exists.assert_not_called()

    def test_dependency_gap_fails_before_any_secret_query(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"velero": {"desired": "enabled"}}
        profile["configuration"] = {"velero": profile["configuration"]["velero"]}
        with patch("cozy_modules.preflight.secret_exists") as exists:
            with __import__("tempfile").TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(PreflightError, "selected modules omit required dependency"):
                    self._preflight(ROOT, self._write_profile(Path(temporary), profile), self._write_delivery(Path(temporary)))
        exists.assert_not_called()

    def test_embedded_delivery_profile_is_supported(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {"ingress": profile["configuration"]["ingress"]}
        profile["delivery"] = self.delivery
        with patch("cozy_modules.preflight.secret_exists", return_value=True), patch(
            "cozy_modules.preflight.secret_key_exists", return_value=True
        ), patch("cozy_modules.preflight.secret_type_matches", return_value=True):
            import tempfile

            with tempfile.TemporaryDirectory() as temporary:
                result = self._preflight(ROOT, self._write_profile(Path(temporary), profile))
        self.assertEqual(result["deliveryProfile"], "embedded")
        self.assertEqual(result["secretReferences"][0]["namespace"], "cozy-modules-system")

    def test_manager_delivery_requires_explicit_runtime_values(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {"ingress": profile["configuration"]["ingress"]}
        delivery = deepcopy(self.delivery)
        delivery["manager"].pop("image")
        delivery["auth"]["proxy"].pop("issuerURL")
        with __import__("tempfile").TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(PreflightError, "delivery.manager.image") as error:
                self._preflight(ROOT, self._write_profile(Path(temporary), profile), self._write_delivery(Path(temporary), delivery))
        self.assertIn("delivery.auth.proxy.issuerURL", str(error.exception))

    def test_login_ca_requirement_fails_before_secret_queries(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {"ingress": profile["configuration"]["ingress"]}
        delivery = deepcopy(self.delivery)
        delivery["ingress"]["tlsSecretName"] = ""
        with patch("cozy_modules.preflight.secret_exists") as exists:
            with __import__("tempfile").TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(PreflightError, "caSecret or delivery.ingress.tlsSecretName"):
                    self._preflight(ROOT, self._write_profile(Path(temporary), profile), self._write_delivery(Path(temporary), delivery))
        exists.assert_not_called()

    def test_image_pull_secret_requires_type_and_data_key(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {"ingress": profile["configuration"]["ingress"]}
        with patch("cozy_modules.preflight.secret_exists", return_value=True), patch(
            "cozy_modules.preflight.secret_key_exists", return_value=True
        ), patch("cozy_modules.preflight.secret_type_matches", side_effect=lambda ref, _: ref["name"] != "cozy-modules-registry-pull"):
            with __import__("tempfile").TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(PreflightError, "wrong Secret type cozy-modules-system/cozy-modules-registry-pull"):
                    self._preflight(ROOT, self._write_profile(Path(temporary), profile), self._write_delivery(Path(temporary)))

    def test_foundation_requires_ready_cozystack_1_8_resources(self) -> None:
        from cozy_modules.preflight import verify_foundation_state

        resources = {
            ("tenant", "root"): {},
            ("package", "cozystack.cozystack-platform"): {},
            ("package", "cozystack.networking"): {},
            ("helmrelease", "cozystack-platform"): {"status": {"conditions": [{"type": "Ready", "status": "True"}]}},
            ("ocirepository", "cozystack-packages"): {"spec": {"ref": {"tag": "1.8.0"}}},
            ("crd", "ciliumnetworkpolicies.cilium.io"): {},
            ("crd", "ciliumclusterwidenetworkpolicies.cilium.io"): {},
            ("storageclass", "replicated"): {},
        }
        with patch("cozy_modules.preflight._kubectl_json", side_effect=lambda _, resource, name, namespace=None: resources[(resource, name)]):
            result = verify_foundation_state(self.profile, Path("/tmp/kubeconfig"))
        self.assertTrue(result["ready"])
        self.assertEqual(result["cozystackVersion"], "1.8.0")
        self.assertEqual(result["monitoringStorageClass"], "replicated")

    def test_foundation_rejects_wrong_package_tag(self) -> None:
        from cozy_modules.preflight import verify_foundation_state

        resources = {
            ("tenant", "root"): {},
            ("package", "cozystack.cozystack-platform"): {},
            ("package", "cozystack.networking"): {},
            ("helmrelease", "cozystack-platform"): {"status": {"conditions": [{"type": "Ready", "status": "True"}]}},
            ("ocirepository", "cozystack-packages"): {"spec": {"ref": {"tag": "1.9.0"}}},
            ("crd", "ciliumnetworkpolicies.cilium.io"): {},
            ("crd", "ciliumclusterwidenetworkpolicies.cilium.io"): {},
            ("storageclass", "replicated"): {},
        }
        with patch("cozy_modules.preflight._kubectl_json", side_effect=lambda _, resource, name, namespace=None: resources[(resource, name)]):
            with self.assertRaisesRegex(PreflightError, "not tagged 1.8.0"):
                verify_foundation_state(self.profile, Path("/tmp/kubeconfig"))

    def test_secret_check_uses_metadata_jsonpath_only(self) -> None:
        from cozy_modules.preflight import secret_exists

        with patch("cozy_modules.preflight.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "my-secret"
            self.assertTrue(secret_exists({"namespace": "tenant-root", "name": "my-secret"}, None))
        command = run.call_args.args[0]
        self.assertIn("jsonpath={.metadata.name}", command)
        self.assertNotIn("-o=json", command)
        self.assertEqual(run.call_args.kwargs["timeout"], 10)

    def test_secret_key_check_only_returns_a_presence_sentinel(self) -> None:
        from cozy_modules.preflight import secret_key_exists

        reference = {"namespace": "cozy-modules-system", "name": "oidc", "key": "client-secret-key"}
        with patch("cozy_modules.preflight.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "present"
            self.assertTrue(secret_key_exists(reference, None))
        command = run.call_args.args[0]
        self.assertIn("go-template={{if index .data \"client-secret-key\"}}present{{end}}", command)
        self.assertNotIn("{.data.client-secret-key}", command)


if __name__ == "__main__":
    import unittest

    unittest.main()
