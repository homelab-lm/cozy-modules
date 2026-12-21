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

## Rollback

Disable child central tracing before removing the root central store. Retained spans follow backend retention, so record the data window as part of the change evidence.
