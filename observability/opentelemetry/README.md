# OpenTelemetry tracing

Cozystack Monitoring provides a trace collector. OpenTelemetry application SDKs export spans to that collector. Tenant tracing may use a local backend or an intentionally configured shared central backend.

## Activation plan

1. Confirm Monitoring is healthy and inspect the current trace collector and storage configuration.
2. Configure root Monitoring with `tracingCentralHost: true` and a `generic` cluster-mode trace storage. Verify the root store and vmauth before enabling a child.
3. Enable `tracingCentral: true` only on an isolated child tenant. Export through OTLP/HTTP and keep each batch below 3 MiB.
4. Configure sampling, attribute redaction, retention, and tenant scope.
5. Deploy two disposable instrumented services and issue one traceable request through both.
6. Verify trace parent-child relationships, tenant visibility, Grafana query results, and no sensitive fixture data in exported attributes.

The included smoke Job emits 100 small OTLP/HTTP traces. The root collector samples 10 percent by default, so this keeps the test lightweight while making a retained trace statistically reliable. Delete the Job after recording its result.

## Reproduce the constrained child isolation test

1. Apply `central-tracing-tenants.yaml` after confirming those test tenant names are unused. Wait for both namespaces and their quotas to reconcile.
2. Apply `central-tracing-monitoring.yaml` and wait for the child Monitoring releases. The test uses replicated storage and reserves 32 CPU, 48 GiB memory, and 32 GiB storage across the full monitoring stack.
3. In the generated `tenant-traceretry/cozystack-values` configuration, preserve the existing values and set `_namespace.tracingCentral: true`. Reconcile the child's `monitoring` HelmRelease. This is a test-only equivalent of the official Tenant template.
4. Apply `central-tracing-policies.yaml`. Confirm the child `otel-traces` collector is ready, then apply and wait for `central-tracing-smoke.yaml`.
5. Run `central-tracing-query.yaml` and verify that the central proxy returns only `cozy-modules-child-trace-smoke`. Run `central-tracing-other-deny.yaml` and verify the unrelated tenant cannot connect. The reader uses the generated tenant credential by reference.
6. Remove the test policies, child Monitoring resource, and both test tenants. Wait until their namespaces and temporary volumes disappear. Root Monitoring must remain ready.

The native `Tenant.monitoring: true` path still needs a production capacity profile and a separate onboarding test.

## Rollback

Disable child central tracing before removing the root central store. Retained spans follow backend retention, so record the data window as part of the change evidence.
