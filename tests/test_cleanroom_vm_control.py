import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch


ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("cleanroom_vm_control", ROOT / "scripts/cleanroom/vm_control.py")
control = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = control
SPEC.loader.exec_module(control)


class CleanroomVMControlTests(unittest.TestCase):
    @patch("cleanroom_vm_control.run")
    def test_sets_boot_order_while_stopped_and_requires_no_pending_change(self, run):
        current = type("Result", (), {"returncode": 0, "stdout": "cur boot: order=scsi0;ide2\n"})()
        run.side_effect = [type("Result", (), {"returncode": 0, "stdout": ""})(), current]
        control.set_boot_order("pve-r630", 9201)
        self.assertIn("qm set 9201 --boot order='scsi0;ide2'", run.call_args_list[0].args[0][-1])

    @patch("cleanroom_vm_control.run")
    def test_rejects_a_boot_order_that_is_still_pending(self, run):
        run.side_effect = [type("Result", (), {"returncode": 0, "stdout": ""})(),
                           type("Result", (), {"returncode": 0, "stdout": "new boot: order=scsi0;ide2\n"})()]
        with self.assertRaisesRegex(RuntimeError, "pending Proxmox configuration"):
            control.set_boot_order("pve-r630", 9201)

    @patch("cleanroom_vm_control.time.sleep")
    @patch("cleanroom_vm_control.run")
    def test_restarts_an_unreachable_test_vm_with_talos_then_qm_stop_fallback(self, run, _sleep):
        ok = type("Result", (), {"returncode": 0, "stdout": ""})()
        running = type("Result", (), {"returncode": 0, "stdout": "status: running"})()
        run.side_effect = [ok, *([running] * 13), ok, ok]
        control.restart_unreachable_test_vm(Path("/private/talosconfig"), "pve-r630", 9201, "10.0.91.151")
        calls = [item.args[0] for item in run.call_args_list]
        self.assertTrue(all(flag in calls[0] for flag in ("shutdown", "--force", "--wait=false")))
        self.assertIn("qm stop 9201", calls[-2][-1])
        self.assertIn("qm start 9201", calls[-1][-1])

    @patch("cleanroom_vm_control.time.sleep")
    @patch("cleanroom_vm_control.run")
    def test_uses_talos_shutdown_and_falls_back_to_qm_stop_after_two_minutes(self, run, _sleep):
        running_status = type("Result", (), {"returncode": 0, "stdout": "status: running"})()
        stopped_status = type("Result", (), {"returncode": 0, "stdout": "status: stopped"})()
        ok = type("Result", (), {"returncode": 0, "stdout": ""})()
        run.side_effect = [ok, ok, ok, *([running_status] * 39), ok, ok, ok, stopped_status, stopped_status, stopped_status]
        control.stop_test_vms(Path("/private/talosconfig"))
        shutdowns = [item for item in run.call_args_list if item.args[0][0] == "talosctl"]
        stops = [item for item in run.call_args_list if "qm stop" in item.args[0][-1]]
        self.assertEqual(len(shutdowns), 3)
        self.assertTrue(all("shutdown" in item.args[0] and "--force" in item.args[0] and "--wait=false" in item.args[0]
                            for item in shutdowns))
        self.assertEqual(len(stops), 3)

    @patch("cleanroom_vm_control.run")
    def test_disk_limits_are_added_to_every_unthrottled_disk(self, run):
        config = ("boot: order=scsi0;ide2\n"
                  "ide2: local:iso/talos.iso,media=cdrom\n"
                  "scsi0: cozy-vlab-nvme:vm-9201-disk-1,iothread=1,size=60G,ssd=1\n"
                  "scsi1: cozy-vlab-nvme:vm-9201-disk-0,iops_rd=1500,iops_wr=1500,iothread=1,size=220G\n")
        run.side_effect = [type("Result", (), {"returncode": 0, "stdout": config})(), type("Result", (), {"returncode": 0, "stdout": ""})()]
        control.set_disk_limits("pve-r630", 9201)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[1].args[0][-1],
                         "qm set 9201 --scsi0 'cozy-vlab-nvme:vm-9201-disk-1,iothread=1,size=60G,ssd=1,"
                         "iops_rd=1500,iops_wr=1500,mbps_rd=100,mbps_wr=100'")

    @patch("cleanroom_vm_control.subprocess.run")
    def test_stop_tolerates_talos_timeouts_when_the_vms_are_already_off(self, run):
        import subprocess

        def answer(args, **_kwargs):
            if args[0] == "talosctl":
                raise subprocess.TimeoutExpired(args, 20)
            return type("Result", (), {"returncode": 0, "stdout": "status: stopped"})()

        run.side_effect = answer
        control.stop_test_vms(Path("/private/talosconfig"))
        self.assertEqual(len([item for item in run.call_args_list if item.args[0][0] == "talosctl"]), 3)

    @patch("cleanroom_vm_control.run")
    def test_does_not_force_stop_when_talos_shutdown_succeeds(self, run):
        ok = type("Result", (), {"returncode": 0, "stdout": ""})()
        stopped_status = type("Result", (), {"returncode": 0, "stdout": "status: stopped"})()
        run.side_effect = [ok, ok, ok, stopped_status, stopped_status, stopped_status]
        control.stop_test_vms(Path("/private/talosconfig"))
        self.assertFalse(any("qm stop" in item.args[0][-1] for item in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
