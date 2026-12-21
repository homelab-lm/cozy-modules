# OpenTelemetry tracing

Cozystack Monitoring provides a trace collector. OpenTelemetry application SDKs export spans to that collector. Tenant tracing may use a local backend or an intentionally configured shared central backend.

## Activation plan

1. Confirm Monitoring is healthy and inspect the current trace collector and storage configuration.
2. Decide local or central storage. A central deployment requires the root tenant to host the trace store before child tenants enable central tracing.
3. Configure sampling, attribute redaction, retention, and tenant scope.
4. Deploy two disposable instrumented services and issue one traceable request through both.
5. Verify trace parent-child relationships, tenant visibility, Grafana query results, and no sensitive fixture data in exported attributes.

## Rollback

Disable child central tracing before removing the root central store. Retained spans follow backend retention, so record the data window as part of the change evidence.
