"""Explicit paid-launch orchestration with durable reservation recovery."""

from dataclasses import replace
from math import ceil, isfinite

from .ledger import BudgetLedger, Lease
from .lifecycle import RentalSpec, RunPodAdapter, VastAdapter


def reservation_cents(hourly_rate: float, ttl_minutes: int) -> int:
    if not isfinite(hourly_rate) or hourly_rate <= 0 or ttl_minutes <= 0:
        raise ValueError("Hourly rate and TTL must be positive.")
    return ceil(hourly_rate * 100 * ttl_minutes / 60)


def launch_vast(ledger: BudgetLedger, adapter: VastAdapter, idempotency_key: str, offer: dict, spec: RentalSpec) -> Lease:
    spec.validate()
    rate = offer.get("dph_total")
    offer_id = offer.get("id")
    if not isinstance(rate, (int, float)) or not isfinite(rate) or rate <= 0 or type(offer_id) is not int or offer_id <= 0 or rate > spec.limits.max_hourly_usd:
        raise ValueError("Vast offer does not satisfy the validated launch specification.")
    fingerprint = f"vast:{offer_id}:{spec.gpu}:{spec.image}:{spec.disk_gb}:{spec.limits.ttl_minutes}"
    lease = ledger.reserve(idempotency_key, "vast", reservation_cents(spec.limits.max_hourly_usd, spec.limits.ttl_minutes), _deadline(spec), fingerprint)
    if lease.resource_id:
        return lease
    lease, claimed = ledger.claim_submission(idempotency_key)
    if not claimed:
        return lease
    resource_id = adapter.launch(offer_id, replace(spec, name=lease.label))
    return ledger.bind(idempotency_key, str(resource_id))


def launch_runpod(ledger: BudgetLedger, adapter: RunPodAdapter, idempotency_key: str, quoted_hourly_rate: float, spec: RentalSpec) -> Lease:
    spec.validate()
    if not isfinite(quoted_hourly_rate) or quoted_hourly_rate <= 0 or quoted_hourly_rate > spec.limits.max_hourly_usd:
        raise ValueError("RunPod quote does not satisfy the validated launch specification.")
    fingerprint = f"runpod:{spec.gpu}:{spec.image}:{spec.disk_gb}:{spec.limits.ttl_minutes}"
    lease = ledger.reserve(idempotency_key, "runpod", reservation_cents(spec.limits.max_hourly_usd, spec.limits.ttl_minutes), _deadline(spec), fingerprint)
    if lease.resource_id:
        return lease
    lease, claimed = ledger.claim_submission(idempotency_key)
    if not claimed:
        return lease
    resource_id = adapter.launch(replace(spec, name=lease.label), request_id=idempotency_key)
    return ledger.bind(idempotency_key, resource_id)


def _deadline(spec: RentalSpec):
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone.utc) + timedelta(minutes=spec.limits.ttl_minutes)
