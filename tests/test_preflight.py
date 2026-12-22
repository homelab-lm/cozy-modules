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
    def setUp(self) -> None:
        self.profile = load_profile(PROFILE)
        self.delivery = DELIVERY

    def _write_profile(self, directory: Path, profile: dict) -> Path:
        target = directory / "profile.json"
        target.write_text(__import__("json").dumps(profile))
        return target

    def test_only_selected_modules_are_checked_for_required_markers(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {"ingress": profile["configuration"]["ingress"]}
        with self.subTest("all Secret metadata exists"):
            with patch("cozy_modules.preflight.secret_exists", return_value=True), patch(
                "cozy_modules.preflight.secret_key_exists", return_value=True
            ):
                import tempfile

                with tempfile.TemporaryDirectory() as temporary:
                    result = preflight(ROOT, self._write_profile(Path(temporary), profile), self.delivery)
        self.assertEqual(result["selectedModules"], ["ingress"])
        self.assertEqual(
            [item["name"] for item in result["secretReferences"]],
            ["cozy-modules-admin", "cozy-modules-oauth2-proxy", "cozy-modules-oidc-client", "cozy-modules-registry-pull"],
        )

    def test_missing_secret_reports_namespace_and_name_without_reading_values(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"velero": {"desired": "enabled"}}
        profile["configuration"] = {"velero": profile["configuration"]["velero"]}
        with patch("cozy_modules.preflight.secret_exists", side_effect=lambda ref, _: ref["name"] != "cozy-backups-creds"), patch(
            "cozy_modules.preflight.secret_key_exists", return_value=True
        ):
            import tempfile

            with tempfile.TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(PreflightError, "missing Secret cozy-velero/cozy-backups-creds"):
                    preflight(ROOT, self._write_profile(Path(temporary), profile), self.delivery)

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
                    preflight(ROOT, self._write_profile(Path(temporary), profile), self.delivery)
        exists.assert_not_called()

    def test_embedded_delivery_profile_is_supported(self) -> None:
        profile = deepcopy(self.profile)
        profile["modules"] = {"ingress": {"desired": "enabled"}}
        profile["configuration"] = {"ingress": profile["configuration"]["ingress"]}
        profile["delivery"] = __import__("json").loads(DELIVERY.read_text())
        profile["delivery"]["manager"]["namespace"] = "cozy-modules-system"
        with patch("cozy_modules.preflight.secret_exists", return_value=True), patch(
            "cozy_modules.preflight.secret_key_exists", return_value=True
        ):
            import tempfile

            with tempfile.TemporaryDirectory() as temporary:
                result = preflight(ROOT, self._write_profile(Path(temporary), profile))
        self.assertEqual(result["deliveryProfile"], "embedded")
        self.assertEqual(result["secretReferences"][0]["namespace"], "cozy-modules-system")

    def test_secret_check_uses_metadata_jsonpath_only(self) -> None:
        from cozy_modules.preflight import secret_exists

        with patch("cozy_modules.preflight.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "my-secret"
            self.assertTrue(secret_exists({"namespace": "tenant-root", "name": "my-secret"}, None))
        command = run.call_args.args[0]
        self.assertIn("jsonpath={.metadata.name}", command)
        self.assertNotIn("-o=json", command)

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
