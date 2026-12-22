# Manager authentication and audit

The public manager uses Keycloak through oauth2-proxy. OIDC is the only
authentication mode accepted by the exposed manager deployment.

`oauth2-proxy` injects `X-Forwarded-Preferred-Username` and
`X-Forwarded-Groups` after it validates a Keycloak session. The manager allows
only principals in `cozystack-cluster-admin`. The manager Service must accept
network traffic only from the oauth2-proxy Pods. This network policy prevents a
workload from bypassing oauth2-proxy and forging those headers.

The emergency manager is a separate port-forward-only Deployment in
`basic-emergency` mode with an independent Basic secret. It has no Ingress and
cannot be used as a Basic fallback on the OIDC-exposed endpoint.

Every plan and apply outcome emits a credential-free JSON audit record with the
principal, authentication mode, operation, outcome, module, resource version,
and timestamp. The laboratory stores those events in stdout for VictoriaLogs.
Set `COZY_MODULES_AUDIT_PATH` only when a production deployment mounts an
append-only audit volume. `/api/audit` exports file-backed records. Query
VictoriaLogs for stdout-backed records.
