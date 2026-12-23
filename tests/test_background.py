import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from cozy_modules import __main__ as cli
from cozy_modules.apply import ApplyError
from cozy_modules.background import start_apply
from cozy_modules.preflight import PreflightError

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "profiles/acceptance/core.json"


class Spawned:
    pid = 4242


class StartApplyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.runs = Path(self.directory.name) / "runs"
        self.calls = []
        self.kubeconfig = Path(self.directory.name) / "kubeconfig"
        cluster = patch("cozy_modules.background.assert_cluster")
        checks = patch("cozy_modules.background.preflight", return_value={"ready": True, "selectedModules": ["etcd"]})
        self.assert_cluster, self.preflight = cluster.start(), checks.start()
        self.addCleanup(cluster.stop)
        self.addCleanup(checks.stop)
        self.addCleanup(self.directory.cleanup)

    def spawn(self, command, **options):
        self.calls.append((command, options))
        return Spawned()

    def start(self, **overrides):
        options = {"max_parallel": 4, "runs": self.runs, "spawn": self.spawn, "alive": lambda pid: False}
        options.update(overrides)
        return start_apply(ROOT, PROFILE, self.kubeconfig, **options)

    def test_returns_at_once_and_leaves_the_ordinary_apply_running(self):
        result = self.start()
        self.assertEqual((result["state"], result["mode"], result["pid"]), ("started", "no-wait", 4242))
        (command, options), = self.calls
        self.assertEqual(command[:2], ["/bin/sh", "-c"])
        self.assertIn(" -m cozy_modules apply ", command[2])
        self.assertIn(" --execute --max-parallel 4", command[2])
        self.assertNotIn("--no-wait", command[2])
        self.assertTrue(options["start_new_session"])
        self.assertIs(options["stdin"], subprocess.DEVNULL)
        self.assertEqual(Path(result["resultFile"]).read_text(), "")
        locks = [path for path in self.runs.glob("*.json") if str(path) != result["resultFile"]]
        self.assertEqual(json.loads(locks[0].read_text())["pid"], 4242)
        self.assertEqual(os.stat(result["logFile"]).st_mode & 0o777, 0o600)

    def test_reports_what_starts_now_and_what_waits(self):
        result = self.start()
        self.assertEqual(result["startsFirst"][:3], ["ingress", "keycloak", "monitoring"])
        self.assertNotIn("seaweedfs", result["startsFirst"])
        self.assertEqual(result["waitsForDependencies"]["seaweedfs"], ["ingress"])
        self.assertEqual(result["waitsForDependencies"]["hubble"], ["monitoring"])

    def test_failed_preflight_starts_nothing(self):
        self.preflight.side_effect = PreflightError("missing Secret reference")
        with self.assertRaises(PreflightError):
            self.start()
        self.assertEqual(self.calls, [])

    def test_second_apply_for_the_same_cluster_is_refused_while_the_first_runs(self):
        self.start()
        with self.assertRaisesRegex(ApplyError, "still running for this cluster"):
            self.start(alive=lambda pid: pid == 4242)
        self.assertEqual(len(self.calls), 1)
        self.start()
        self.assertEqual(len(self.calls), 2)

    def test_throwaway_environment_is_removed_by_the_detached_run(self):
        with patch.dict(os.environ, {"COZY_MODULES_RUNTIME": "/tmp/runtime with space"}):
            self.start()
        (command, options), = self.calls
        self.assertTrue(command[2].endswith("; status=$?; rm -rf -- '/tmp/runtime with space'; exit $status"))
        self.assertNotIn("COZY_MODULES_RUNTIME", options["env"])


class NoWaitCommandTests(unittest.TestCase):
    def test_no_wait_without_execute_is_rejected(self):
        arguments = ["cozy_modules", "--catalog", str(ROOT), "apply", "--profile", str(PROFILE),
                     "--kubeconfig", "/nonexistent", "--no-wait"]
        with patch("sys.argv", arguments), patch("cozy_modules.background.start_apply") as start, \
                patch("sys.stderr"):
            self.assertEqual(cli.main(), 2)
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
