from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from gpu.providers.controller import cleanup, recover_submitted
from gpu.providers.budget_runner import main as runner
from gpu.providers.ledger import BudgetLedger, BudgetPolicy, LedgerError


class Provider:
    def __init__(self, resources):
        self.resources, self.destroyed = resources, []

    def list_resources(self):
        return list(self.resources)

    def destroy(self, resource_id):
        self.destroyed.append(resource_id)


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

    def test_uncertain_submission_binds_only_exact_label(self):
        lease = self.ledger.reserve("request-1", "vast", 500, self.deadline)
        self.ledger.submitted(lease.key)
        provider = Provider([{"id": 7, "label": lease.label}])
        self.assertEqual(recover_submitted(self.ledger, "vast", provider), ["bound:request-1"])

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

    def test_report_runner_reopens_persisted_policy(self):
        self.ledger.reserve("request-1", "vast", 500, self.deadline)
        self.assertEqual(runner(["reconcile", "--database", str(self.ledger.path), "--campaign", "campaign-a"]), 0)
