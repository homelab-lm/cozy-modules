import unittest
from pathlib import Path


class BootBoxRehearsalDocumentTests(unittest.TestCase):
    def test_document_records_isolation_and_runtime_boundaries(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "hardware/bootbox/PXE-REHEARSAL.md").read_text()

        for requirement in (
            "private bridge",
            "Smee v0.15.1",
            "DHCP Discover",
            "TFTP",
            "HTTP",
            "VLAN 99",
            "VLAN 98",
            "without writing internal disks",
        ):
            self.assertIn(requirement, text)


if __name__ == "__main__":
    unittest.main()
