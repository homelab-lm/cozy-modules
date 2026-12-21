# Manager release candidate evidence

December 21, 2026 — `cozy-vlab-dell`.

| Check | Result |
|---|---|
| Candidate source commit | `d473a8fc055eb2ace1f9900d41d3980b8babd4bb` |
| Artifact | `oci://registry-miguel.cozy-vlab-dell.10-0-91-190.nip.io/homelab/cozy-modules:v0.1.0-rc.1` |
| Digest | `sha256:078b6fa567e9efb40a682c30543fedc2c09aac770845eb6b78d9aa5b5e706205` |
| Repository | `tap-homelab-cozy-modules`, Ready; digest matches publication |
| Package | `homelab.cozy-modules/default`, Ready |
| Manager | `cozy-modules-system/manager` HelmRelease and Deployment Ready |
| Manager health | HTTP 200 |
| Authentication | Unauthenticated `/api/modules` HTTP 401; authenticated HTTP 200 |
| Inventory | All 22 module/provider entries returned |
| Native plan smoke | Etcd enable preview HTTP 200, result `Already enabled.` |
| Private access | ClusterIP service and deny-ingress policy; Tailscale-bound administrative port forward |

Metadata, profile and integration tests passed before publication. The Helm and `cozypkg` checks passed with the expected privileged-component warning for cluster-scoped administrative RBAC. The password is stored in a local private file and a Kubernetes Secret; it is intentionally absent from this repository.

This proves the candidate manager's registration, availability, authentication, live resource observations and non-mutating plan path. External compute and destructive/compound module procedures are guided operations; they are not automatically run by the manager.
