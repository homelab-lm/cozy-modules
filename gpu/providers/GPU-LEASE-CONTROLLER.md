# Persistent GPU rental control

`BudgetLedger` reserves campaign and provider budgets in SQLite before any
explicit launch caller contacts a provider. Amounts use integer cents and a
WAL transaction so concurrent controllers cannot oversubscribe a campaign.

The caller records `submitted` before the provider request. On a timeout or a
lost response it lists resources and binds only a single exact ownership label.
It never retries a paid create automatically. A collision of exact labels is an
error requiring operator review.

The controller never starts a rental. The scheduled runner recovers known
submissions and cleans overdue exact ID-plus-label leases. Its default mode is
dry-run. Execute mode uses the provider token injected from a Secret and retains
`cleanup-pending` when a destroy request fails. `packages/reaper` remains
disabled until an operator supplies a persistent PVC, an immutable controller
image and Secret references for provider tokens.

The reservation is a conservative campaign ceiling for the quoted hourly rate
and lease duration. Storage, bandwidth, tax, provider outages and delayed
termination may change actual billing. Use provider-verified quotes, especially
for RunPod, and monitor billing independently. The scheduler reports overdue
unknown submissions and unconfirmed deletion while retaining their budget.
Keep provider credentials and the persistent ledger outside source control.
