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

## v0.2.0 and the v0.2.1 laboratory delivery fix

December 22, 2026 — `cozy-vlab-dell`. The workstream results and acceptance
criteria are tracked in [the roadmap](V0.2-ROADMAP.md) and [issue #64](https://github.com/homelab-lm/cozy-modules/issues/64).

| Check | Result |
|---|---|
| Runtime image source | `39b35200afe5123eb8411d58fcbc28c5150f9406` |
| Runtime image | `registry-miguel.cozy-vlab-dell.10-0-91-190.nip.io/homelab/cozy-modules-manager@sha256:54d1e746fbc4a356245a13bcdc0f4239289fa37fcc060622949cd3cee700bd86` |
| Initial package source | `a79a6b28aabb0117df36ba55e40de25900b1d5ff` |
| Initial package tag/digest | `v0.2.0` / `sha256:9b1cbc8ca54d8d2dc193634a6475f0846c7174bfbe4c6e21c18fe3527ba83a94` |
| Delivery fix source | `3d4a826fe89dc0346159335902ca35194248c7da` |
| Installed OCI package tag/digest | `v0.2.1` / `sha256:f8429fc689c733cccd5d267eb03a69b97a913742ddc1be499ffb36ca8f80f759` |
| Installed manager HelmRelease | `0.2.1+e22e0ec76276`, Ready, both deployments rolled out |
| Tests | 116 unit/contract tests (78 core, 37 GPU provider, 1 storage); 22 catalog entries and both profiles validated; Helm lint and cozypkg validation passed with the expected privileged component warning |
| CI | Validate workflow passed on PR #80 and main |
| Image | Linux amd64 started with network disabled and a read-only filesystem; pinned kubectl v1.36.5; disposable Pod pulled the exact digest on cp03 and was removed |
| OIDC | Real Keycloak login as `miguel`, identity HTTP 200; 22 cards returned HTTP 200 (16.492 s); unauthorized spoofed forwarded headers redirected HTTP 302 |
| Configuration | Hubble live comparison returned HTTP 200, `in-sync`, with no differences |
| Plan/audit | KEDA enable preview returned HTTP 200, outcome `blocked` for direct activation; authenticated actor and time confirmed in manager stdout and VictoriaLogs |
| Emergency access | Separate Tailscale port-forward returned identity HTTP 200 after reconnecting to the new deployment |
| Cluster before/after | 11/11 nodes Ready, 159/159 HelmReleases Ready, 36/36 PVCs Bound; zero NVIDIA GPU allocatable |

Both package tags are immutable. The first v0.2.0 rollout exposed a race in
Flux values reconciliation, missing root ingress egress, and an OIDC cookie
response exceeding the default NGINX buffer. The manager's Kubernetes reads
also required an explicit projected-token kubeconfig (no secret contents).
PR #80 and the scoped Dell delivery policy correct these issues. The final
artifact uses the same tested runtime image and chart 0.2.1, published under
its own tag rather than overwriting v0.2.0.

At 2026-12-22T14:20:16.220044Z, the real preview produced the following
sanitized administrative record. VictoriaLogs returned the same event with
namespace `cozy-modules-system`, container `manager`, and ingest time
2026-12-22T14:20:16.220414Z.

```json
{"action":"plan","authMode":"trusted-proxy","module":"keda","operation":"enable","outcome":"blocked","principal":"miguel","resourceVersion":null,"timestamp":"2026-12-22T14:20:16.220044Z"}
```

The optional file-backed audit claim was intentionally left unconfigured due
to the existing replicated storage constraint. The UI's audit dialog
accurately reports no file-backed records; the cluster log query proves
collection. Use the native logging service for retention and audit searches.

## Cleanroom core replication — 2026-12-23

PR #82 was merged as `777adf90cba4432aefc80270d9aa7fd2b1e811fe`. From the repository-only bootstrap and a protected base snapshot, two core-profile `apply --execute` runs each reached all 11 selected module readiness probes and manager OIDC HTTP 200. The successful second apply took 1455.608 seconds (command duration 1458.284 seconds).

The shutdown did not pass in a single run. Three shutdown defects were found and fixed during these runs (PRs #83, #84 and #85). Earlier `disable --execute` attempts on the second cluster were interrupted, and by 06:31Z they had already left OpenTelemetry, NFS CSI, KEDA, Hubble and Gateway disabled. Control-plane VM 9201 was powered off from about 05:48Z until it was started again after 06:17Z; in that window platform release revision 7 failed (06:12:52Z) and the `cozystack.velero` Package was re-created three seconds later. With three nodes Ready and the platform release at revision 8 (06:23:00Z), the final `disable --execute` finished at 06:34Z for all six modules (`replication-full-2-disable-execute-final.json`); only Velero still needed changes in that run. SeaweedFS and ingress stayed enabled. A single uninterrupted disable of all six modules from a fully enabled cluster has not been recorded.

A five-minute follow-up found the three package-owned add-ons and HelmReleases absent, no selected PVCs/PVs, and the platform HelmRelease Ready at generation 8 / observedGeneration 8.

Two independent read-only checks followed. The three cleanroom VMs were cold-booted at 06:54Z; five samples between 06:55:51Z and 06:57:58Z showed no `cozystack.keda`, `cozystack.nfs-driver` or `cozystack.velero` Package and no HelmRelease of the disabled modules. That boot was stopped at 06:58Z because the lab Raft term rose from 947 to 950 while the VMs started (`post-disable-cold-boot-check.json`). The VMs were started again between 06:59Z and 07:02Z. The cluster settled at 07:06:05Z with 3/3 nodes Ready, and during the next five minutes there was still no Package, HelmRelease or pod of the disabled modules; the manager panel answered HTTP 302 and the lab Raft term stayed at 950 (`post-disable-settled-check.json`).

That check also found a side effect the shutdown checks do not detect: with Velero disabled, the Cozystack `cozy-backup-controller/backupstrategy-controller` HelmRelease is not Ready (`DependencyNotReady`, it depends on `cozy-velero/velero`), which leaves 108 of 109 HelmReleases Ready. Its pods keep running. Later the same day Velero turned out not to stay disabled; see the next section.

The lab Raft term stayed at 945 through the first sample and ended at 947 (`+2`). The two later boots of the cleanroom VMs described above raised it to 950. No module repair was performed after apply. ComputePlane, child-tenant Monitoring, GPU cleanup, and production-profile acceptance remain outside this evidence. Machine-readable results and run logs are in `evidence/core-acceptance-2026-12-23/` and `verification.json`.

The shutdown wait should capture the platform HelmRelease generation before the package patch. [Issue #86](https://github.com/homelab-lm/cozy-modules/issues/86) tracks that follow-up.

## Fast package shutdown and Velero ownership — 2026-12-23

These runs used the same cleanroom cluster after the checks above, with its three VMs left running.

Re-enabling after a shutdown exposed a defect: the shutdown sets `tracingCollector.enabled: false` on the root Monitoring resource and the enable recipe did not set it back, so `apply --execute` waited for the `otel-traces` Deployment and failed after 1444.46 seconds with the other ten modules Ready (`reenable-1-apply-failed.json`). The recipe now sets `tracingCollector.enabled: true`; the next apply reached 11/11 modules in 35.878 seconds (`reenable-2-apply.json`).

Velero is not an optional package. Cozystack 1.8.0 emits `cozystack.velero` in `packages/core/platform/templates/bundles/system.yaml` with the default system packages of the full variants, because `backupstrategy-controller` depends on it; only NFS CSI and KEDA are controlled by `bundles.enabledPackages`. A shutdown started at 08:23:41Z removed the three bundle entries and deleted the three Packages, and helm-controller re-created `cozystack.velero` at 08:23:50Z, three seconds into platform revision 12, while `enabledPackages` held only the two Keycloak packages. The revision 12 manifest contains the `cozystack.velero` Package and only the PackageSources of KEDA and NFS CSI (`velero-system-bundle-finding.json`). The statement above that Velero ended disabled was true only until the next platform upgrade; the same re-creation at 06:12:55Z had been attributed to a failed upgrade. `disable` now refuses Velero and names `bundles.disabledPackages` as the supported path.

With KEDA and NFS CSI enabled again (86.989 seconds, 11/11 modules, manager OIDC HTTP 200), one `disable --execute` of KEDA, NFS CSI, Hubble, Gateway, and OpenTelemetry finished in 61 seconds of wall time: one bundle patch for both packages, both Packages deleted without waiting for the platform, and no Package re-created (`disable-execute.json`). The cluster settled at 08:37:47Z with 3/3 nodes and 110/110 HelmReleases Ready, and for the next five minutes showed no Package, HelmRelease, or pod of the five modules, with Velero and `backupstrategy-controller` Ready (`post-disable-check.json`). The lab Raft term stayed at 950 through all of these runs. Evidence is in `evidence/fast-shutdown-2026-12-23/`.

## Parallel apply — 2026-12-23

`apply --execute` now lets up to `--max-parallel` modules (default 4) wait for readiness at the same time once their dependencies have finished. Writes are still made one at a time, package entries that start together go in one platform write, and Hubble runs alone because it restarts Cilium on every node. The result reports per-module timings.

On the cleanroom cluster, re-enabling KEDA, NFS CSI, Hubble, Gateway, and OpenTelemetry took 198.242 seconds one by one and 131.557 seconds in parallel. A third round that also merged the package writes took 153.235 seconds. Each round disables and re-enables Hubble, so the spread between rounds is dominated by the Cilium restart.

From the base snapshot, a parallel `apply --execute` reached 11/11 modules and manager OIDC HTTP 200 in 992.01 seconds, against 1455.608 seconds for the one-by-one run recorded above. The two runs are not like for like: the test VM disks were limited to 1500 IOPS and 100 MB/s in the parallel run and unlimited in the earlier one. The longest chain was Monitoring (405 seconds), then SeaweedFS (444 seconds, started only after Monitoring), Hubble (75 seconds), and the manager with login (66 seconds). Image pulls were 43 distinct images and 3.1 GiB, the slowest 55 seconds. Flux ran with `--concurrent=5` and `--requeue-dependency=30s` and emitted 360 DependencyNotReady events during the apply.

A first attempt at that run was stopped by the lab guard. With unthrottled test VM disks the lab Raft term rose from 950 to 955 about two minutes after the third test VM started, while host I/O wait on pve-r640 went from 0.8% to 7.4%. The cleanroom tooling now applies the disk limits after every rollback, snapshot, and bootstrap. With the limits and a staggered VM start the lab term rose by one (955 to 956) across boot and install; the two measures were not tested separately. Evidence is in `evidence/parallel-apply-2026-12-23/`.

## Start order and ComputePlane — 2026-12-23

SeaweedFS no longer waits for Monitoring, and when slots are scarce the modules the manager needs (Ingress, Keycloak) start first, then the modules that others wait for.

From the base snapshot, `apply --execute` at `9ec957c` reached 11/11 modules and manager OIDC HTTP 200 in 839.657 seconds, against 992.01 seconds for the parallel run above. SeaweedFS was Ready at 557 seconds instead of 851. The heavy modules slowed each other down: Monitoring took 626 seconds (405 before), Keycloak 666 (560 before), and Etcd 237 (102 before). The longest chain is now Keycloak, then OpenTelemetry (ready at 709 seconds), Hubble alone (781), and the manager with login (59 seconds).

ComputePlane was then enabled on the same cluster with the tool. `apply --execute` returned success after 862.905 seconds with 12/12 modules; its probe covers the Tenant flag, the tenant module, `WorkloadsReady`, the control-plane Deployment, and the `computeplane-cluster-cilium` HelmRelease. The nested cluster had one Ready worker on v1.35.6, reached through the tenant ingress host. A disposable `pause` pod became Ready there in 52 seconds and its namespace was deleted. The other nested add-ons were still installing when the probe passed. ComputePlane was removed afterwards with `computeplane: false` on the Tenant; there is no disable recipe for it.

Both runs disturbed the lab that shares the NVMe pools, with the test VM disks limited to 1500 IOPS and 100 MB/s: its Raft term rose from 961 to 973 across the from-scratch run and from 973 to 993 while ComputePlane installed. During an earlier attempt its etcd logged `slow fdatasync` of 1 to 8.3 seconds on the pve-r640 members. The lab kept 11/11 nodes and 159/159 HelmReleases Ready throughout; by owner decision the guard now stops on a lost lab node or HelmRelease, not on elections. Evidence is in `evidence/start-order-2026-12-23/`.

Not covered: a child tenant with native Monitoring. The fixture reserves 32 CPU and 48 GiB of memory; with the core profile installed the cleanroom nodes had 17 CPU and 25 GiB unrequested.

## Apply without waiting — 2026-12-23

`apply --execute --no-wait` checks the request, leaves the ordinary apply running in a detached process on the operator's machine, and returns.

From the base snapshot, with a light profile (Ingress, Etcd, NFS CSI, Gateway, Keycloak, and KEDA; Monitoring, SeaweedFS, Velero, Hubble, and OpenTelemetry disabled), the command returned in 5 seconds. The detached apply reached 6/6 modules and manager OIDC HTTP 200 in 629.672 seconds. Keycloak alone was Ready at 571 seconds; every other module was Ready within 174 seconds. On a cluster with all 11 modules already installed, the command returned in 5 seconds and the detached apply finished in 9 seconds with everything in sync.

The lab Raft term rose from 995 to 1020 while the test VMs booted and reconciled their base, and by one more during the light install. Evidence is in `evidence/no-wait-2026-12-23/`.

## Remaining environment acceptance

- Native tenant flags and Hubble configuration can be planned against the
  live state. Recipes represent the other platform components and provider
  prerequisites declaratively, but the independent native installation paths
  and manual parameters still need target environment acceptance before
  claiming a repeatable four-rack deployment. Existing independent native
  KEDA, Velero, and Keycloak installations are explicitly distinguished from
  desired platform bundle membership.
- No paid GPU rentals were created for this release. The durable provider
  ledger, aggregated $20 per-provider budget and reaper schedule were tested
  with simulated provider responses. The scheduler is disabled until a
  persistent journal and authorized provider credentials are configured.
  Physical GPU passthrough, GPU Operator/HAMi on actual Cozystack GPU nodes,
  and BootBox PXE need hardware tests.
- A new deployment needs registry trust, network policy, environment-specific
  parameters and existing Secret references. The root tenant Cilium egress
  policy is included in the Dell delivery profile directory. No secrets are
  committed.
- Replicated storage capacity and two pre-existing Released test PVs remain
  follow-up items. No new application workloads or storage volumes were
  created during this release.
