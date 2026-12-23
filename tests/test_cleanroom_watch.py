import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("cleanroom_watch", ROOT / "scripts/cleanroom/watch-lab-raft.py")
watch = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = watch
SPEC.loader.exec_module(watch)


class CleanroomWatchTests(unittest.TestCase):
    @patch("cleanroom_watch.run")
    def test_reads_consistent_lab_term_from_all_members(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout="""NODE          MEMBER             DB SIZE   IN USE            LEADER             RAFT INDEX   RAFT TERM   RAFT APPLIED INDEX   LEARNER   PROTOCOL
10.0.91.171   abc                1         1                 abc                21           945         21                   false     3.7.2
10.0.91.172   def                1         1                 abc                21           945         21                   false     3.7.2
10.0.91.173   ghi                1         1                 abc                21           945         21                   false     3.7.2
""")
        self.assertEqual(watch.read_term(Path("/private/talosconfig")), 945)

    @patch("cleanroom_watch.run")
    def test_rejects_disagreeing_terms(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout="""NODE          MEMBER             DB SIZE   IN USE            LEADER             RAFT INDEX   RAFT TERM   RAFT APPLIED INDEX   LEARNER   PROTOCOL
10.0.91.171   abc                1         1                 abc                21           945         21                   false     3.7.2
10.0.91.172   def                1         1                 abc                21           946         21                   false     3.7.2
10.0.91.173   ghi                1         1                 abc                21           945         21                   false     3.7.2
""")
        with self.assertRaisesRegex(RuntimeError, "different Raft terms"):
            watch.read_term(Path("/private/talosconfig"))


if __name__ == "__main__":
    unittest.main()
