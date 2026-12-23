import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("cleanroom_bootstrap", ROOT / "scripts/cleanroom/bootstrap.py")
bootstrap = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = bootstrap
SPEC.loader.exec_module(bootstrap)


class CleanroomBootstrapTests(unittest.TestCase):
    @patch("cleanroom_bootstrap.run")
    def test_reset_preserves_boot_assets_and_wipes_only_cleanroom_data(self, run):
        bootstrap.reset_test_nodes(Path("/private/talosconfig"))
        args = run.call_args.args[0]
        self.assertIn("--system-labels-to-wipe", args)
        self.assertEqual(args[args.index("--system-labels-to-wipe") + 1], "STATE,EPHEMERAL,ETCD")
        self.assertEqual(args[args.index("--user-disks-to-wipe") + 1], "/dev/sdb")
        self.assertNotIn("--wipe-mode", args)
        self.assertIn("--wait=false", args)


if __name__ == "__main__":
    unittest.main()
