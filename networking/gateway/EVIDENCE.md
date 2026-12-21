# Gateway runtime evidence

Recorded against `admin@cozy-vlab-dell` on December 21, 2026.

| Check | Result |
|---|---|
| Root Gateway module | HelmRelease Ready |
| GatewayClass | Cilium accepted the `cilium` class |
| Root Gateway | Programmed at `10.0.91.191` |
| Certificate mode | Existing wildcard Secret |
| Route | Root HTTPRoute accepted and backend reference resolved |
| HTTPS request | Returned `gateway-root-smoke` through the Gateway address |
| Certificate | Development root CA and wildcard SAN for the root tenant domain |
| Inherited child route | Authorized `tenant-gatewayinherit` route was Accepted and returned `gateway-inherited-smoke` through the root Gateway |
| Unattached child route | `tenant-gatewayother` route was rejected with `NotAllowedByListeners` |

The dashboard and API remained on the existing ingress controller during this test. Gateway API platform publishing was not enabled.

The inherited child route needs an explicit namespace in `gateway.attachedNamespaces`. The test temporarily appended `tenant-gatewayinherit`, waited for the root Gateway's `TenantGateway` controller to label that namespace, and restored the exact previous attachment list after the proof. Both child tenants and their namespaces were removed after the test.
