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

The dashboard and API remained on the existing ingress controller during this test. Gateway API platform publishing was not enabled.

The inherited child-tenant route test exposed an attachment rule: the child namespace was not in the root Gateway's allowed namespace selector. The isolated child tenant was removed after the finding. The manager records this as a separate attachment-configuration test rather than treating root Gateway success as child-route evidence.
