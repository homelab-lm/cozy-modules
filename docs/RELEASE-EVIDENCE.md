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

## Stable v0.1.0

| Check | Result |
|---|---|
| Reviewed source | `5789258295f824b6bc43d117de4607c105778d33` |
| GitHub release | [v0.1.0](https://github.com/homelab-lm/cozy-modules/releases/tag/v0.1.0) |
| OCI reference | `oci://registry-miguel.cozy-vlab-dell.10-0-91-190.nip.io/homelab/cozy-modules:v0.1.0` |
| Digest | `sha256:55dce588a7d025a99f102aa867c3cbf8d94ad1baed768ed6911006dac993c4a6` |
| Installed repository | `tap-homelab-cozy-modules` materialized the exact stable digest |
| Installed manager chart | `0.1.1+a8f41415d286`, Ready |
| Verification | 51 unit and contract tests passed; complete lab and production profiles validated |
| Authenticated API | HTTP 200 returned 22 module/provider entries and 22 verification results |
| Idempotent activation preview | HTTP 200 for KEDA; existing native Package detected, no platform patch proposed |
| Cluster audit | 11/11 nodes Ready, 159/159 HelmReleases Ready, 36/36 PVCs Bound; existing Coolify and Dokploy Ready; both BSLs Available |

The stable artifact replaces the candidate through the existing pinned OCIRepository and preserves the installed Package identity. The port forward reconnected following the manager deployment rollout. Credential material remains outside Git. The [acceptance summary](FINAL-STATUS.md) records the physical and child-tenant follow-up gates.
