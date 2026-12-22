from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from threading import Event
import unittest

from gpu.providers.controller import cleanup, recover_submitted
from gpu.providers.launch import launch_vast, reservation_cents
from gpu.providers.ledger import BudgetLedger, BudgetPolicy, LedgerError
from gpu.providers.lifecycle import RentalLimits, RentalSpec


class Provider:
    def __init__(self, resources):
        self.resources, self.destroyed = resources, []

    def list_resources(self):
        return list(self.resources)

    def destroy(self, resource_id):
        self.destroyed.append(resource_id)


class VastLaunchMock:
    def __init__(self):
        self.calls = []

    def launch(self, offer_id, spec):
        self.calls.append((offer_id, spec.name))
        return 7


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = BudgetLedger(Path(self.temp.name) / "leases.db", "campaign-a", BudgetPolicy(1000, {"vast": 700, "runpod": 600}))
        self.deadline = datetime.now(timezone.utc) + timedelta(minutes=10)

    def tearDown(self):
        self.temp.cleanup()

    def test_idempotency_and_campaign_budget_are_atomic(self):
        first = self.ledger.reserve("request-1", "vast", 500, self.deadline)
        self.assertEqual(first.label, self.ledger.reserve("request-1", "vast", 500, self.deadline).label)
        with self.assertRaises(LedgerError):
            self.ledger.reserve("request-2", "vast", 300, self.deadline)

    def test_closed_lease_still_consumes_campaign_budget(self):
        lease = self.ledger.reserve("request-1", "vast", 500, self.deadline)
        self.ledger.bind(lease.key, "7")
        self.ledger.close(lease.key)
        with self.assertRaises(LedgerError):
            self.ledger.reserve("request-2", "vast", 600, self.deadline)

    def test_uncertain_submission_binds_only_exact_label(self):
        lease = self.ledger.reserve("request-1", "vast", 500, self.deadline)
        self.ledger.submitted(lease.key)
        provider = Provider([{"id": 7, "label": lease.label}])
        self.assertEqual(recover_submitted(self.ledger, "vast", provider, True), ["bound:request-1"])

    def test_launch_uses_ledger_label_and_validated_offer_price(self):
        adapter = VastLaunchMock()
        spec = RentalSpec("cozy-modules-user", "RTX", "image", 10, RentalLimits(0.5, 1, 30))
        lease = launch_vast(self.ledger, adapter, "request-1", {"id": 9, "dph_total": 0.5}, spec)
        self.assertEqual(lease.resource_id, "7")
        self.assertEqual(adapter.calls, [(9, lease.label)])

    def test_repeated_launch_does_not_send_second_provider_request(self):
        adapter = VastLaunchMock()
        spec = RentalSpec("cozy-modules-user", "RTX", "image", 10, RentalLimits(0.5, 1, 30))
        offer = {"id": 9, "dph_total": 0.5}
        launch_vast(self.ledger, adapter, "request-1", offer, spec)
        launch_vast(self.ledger, adapter, "request-1", offer, spec)
        self.assertEqual(len(adapter.calls), 1)

    def test_concurrent_launch_claim_prevents_second_paid_request(self):
        adapter = VastLaunchMock()
        started, release = Event(), Event()
        def launch(offer_id, spec):
            adapter.calls.append((offer_id, spec.name))
            started.set()
            if not release.wait(5):
                raise RuntimeError("test launch timed out")
            return 7
        adapter.launch = launch
        spec = RentalSpec("cozy-modules-user", "RTX", "image", 10, RentalLimits(0.5, 1, 30))
        offer = {"id": 9, "dph_total": 0.5}
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(launch_vast, self.ledger, adapter, "request-1", offer, spec)
            self.assertTrue(started.wait(5))
            try:
                second = executor.submit(launch_vast, self.ledger, adapter, "request-1", offer, spec).result(5)
                self.assertEqual(second.state, "submitted")
            finally:
                release.set()
            self.assertEqual(first.result(5).resource_id, "7")
        self.assertEqual(len(adapter.calls), 1)

    def test_reservation_uses_max_rate_and_reuses_persisted_deadline(self):
        adapter = VastLaunchMock()
        spec = RentalSpec("cozy-modules-user", "RTX", "image", 10, RentalLimits(0.5, 1, 30))
        lease = launch_vast(self.ledger, adapter, "request-1", {"id": 9, "dph_total": 0.1}, spec)
        self.assertEqual(lease.cents, reservation_cents(0.5, 30))
        self.assertEqual(self.ledger.reserve("request-1", "vast", lease.cents, self.deadline, lease.fingerprint).deadline, lease.deadline)

    def test_cleanup_will_not_delete_prefix_only_match(self):
        lease = self.ledger.reserve("request-1", "vast", 500, datetime.now(timezone.utc) - timedelta(seconds=1))
        self.ledger.bind(lease.key, "7")
        provider = Provider([{"id": 7, "label": "cozyctl-campaign-a-somebody-else"}])
        self.assertEqual(cleanup(self.ledger, "vast", provider, True), ["error:request-1"])
        self.assertEqual(provider.destroyed, [])

    def test_dry_run_reports_without_destroying(self):
        lease = self.ledger.reserve("request-1", "vast", 500, datetime.now(timezone.utc) - timedelta(seconds=1))
        self.ledger.bind(lease.key, "7")
        provider = Provider([{"id": 7, "label": lease.label}])
        self.assertEqual(cleanup(self.ledger, "vast", provider, False), ["would-destroy:request-1"])
        self.assertEqual(provider.destroyed, [])

    def test_dry_run_does_not_transition_submitted_or_cleanup(self):
        lease = self.ledger.reserve("request-1", "vast", 500, datetime.now(timezone.utc) - timedelta(seconds=1))
        self.ledger.submitted(lease.key)
        provider = Provider([])
        self.assertEqual(recover_submitted(self.ledger, "vast", provider, False), ["awaiting:request-1"])
        self.assertEqual(cleanup(self.ledger, "vast", provider, False), ["awaiting:request-1"])
        self.assertEqual(self.ledger.get(lease.key).state, "submitted")

    def test_destroy_requires_fresh_absence(self):
        lease = self.ledger.reserve("request-1", "vast", 500, datetime.now(timezone.utc) - timedelta(seconds=1))
        self.ledger.bind(lease.key, "7")
        provider = Provider([{"id": 7, "label": lease.label}])
        self.assertEqual(cleanup(self.ledger, "vast", provider, True), ["retry:request-1"])
        self.assertEqual(self.ledger.get(lease.key).state, "cleanup-pending")

    def test_expired_reservation_cannot_be_submitted(self):
        lease = self.ledger.reserve("request-1", "vast", 100, datetime.now(timezone.utc) - timedelta(seconds=1))
        with self.assertRaises(LedgerError):
            self.ledger.claim_submission(lease.key)
        self.assertEqual(self.ledger.get(lease.key).state, "reserved")

    def test_destroy_checks_id_even_if_label_changes(self):
        lease = self.ledger.reserve("request-1", "vast", 100, datetime.now(timezone.utc) - timedelta(seconds=1))
        self.ledger.bind(lease.key, "7")
        provider = Provider([{"id": 7, "label": lease.label}])
        def destroy(resource_id):
            provider.resources = [{"id": 7, "label": "different"}]
        provider.destroy = destroy
        self.assertEqual(cleanup(self.ledger, "vast", provider, True), ["retry:request-1"])
        self.assertEqual(self.ledger.get(lease.key).state, "cleanup-pending")

    def test_cleanup_error_does_not_persist_provider_response(self):
        lease = self.ledger.reserve("request-1", "vast", 100, datetime.now(timezone.utc) - timedelta(seconds=1))
        self.ledger.bind(lease.key, "7")
        provider = Provider([{"id": 7, "label": lease.label}])
        def destroy(resource_id):
            raise RuntimeError("sensitive provider response")
        provider.destroy = destroy
        self.assertEqual(cleanup(self.ledger, "vast", provider, True), ["retry:request-1"])
        self.assertEqual(self.ledger.get(lease.key).error, "Provider cleanup could not be confirmed.")

