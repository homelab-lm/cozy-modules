# Cozy Modules manager chart

This chart deploys the private manager as an OAuth2-proxy sidecar pattern. The manager binds only to loopback inside its Pod. The Service and Ingress expose the OAuth2 proxy port, so identity headers reach the manager only through the local trusted proxy.

The chart creates a `KeycloakClient` for the `cozy` realm. It references an operator-managed client Secret and a separately managed OAuth2 proxy cookie Secret. It never renders either Secret.

For cleanroom acceptance, `auth.bootstrapUser` can reconcile one explicitly
named `KeycloakRealmUser` from an already-created password Secret. It is off by
default, belongs to the configured administrator group, and does not expose or
generate a password. A normal environment should use its established identity
source instead.

The `privileged: true` package component requests explicit Cozystack installation confirmation because the manager needs narrow cluster-scoped RBAC. In Cozystack 1.8 the confirmation marker also makes the component namespace Pod Security `privileged`. It does not grant privileged Linux container access. Both manager and proxy use a restricted Pod security context. Removing the marker would allow a restricted namespace, while losing Cozystack's privileged-component confirmation gate. The release stays administrator-installed and is never registered as a tenant Marketplace card.

The emergency manager is a separate ClusterIP-only Deployment for an administrator-initiated port-forward. It has its own Basic authentication Secret and no Ingress.

The chart also creates the tenant-root `CiliumNetworkPolicy` that permits the
selected Ingress controller to reach the OAuth proxy on TCP 4180. The
Kubernetes `NetworkPolicy` still limits traffic arriving at the manager Pod.
Both selectors are values so a Cozystack environment can use its own Ingress
controller labels without applying a separate policy after the chart.

## Release requirements

- Replace the example manager image digest with the immutable digest emitted by
  the `manager-v*` release workflow. The image is published to GHCR over
  standard HTTPS. Add an image-pull Secret only if the GitHub package remains
  private for the target cluster.
- Configure the production host, TLS Secret and Keycloak issuer URLs.
- Create the OAuth2 proxy cookie Secret before installation.
- Confirm the Keycloak client reconciles before exposing the Ingress.
- Set `manager.audit.existingClaim` only when durable local audit storage is required. The manager also emits structured audit events to stdout for VictoriaLogs.

Use `values-ci.yaml` for local rendering only. It contains invalid registry hosts and cannot start a workload.
