# Cozy Modules Cleanroom Acceptance Report

## Strict result

**Incomplete.** The strict objective requires one command, starting from the reviewed commit, complete profile, and pre-created Secrets, to install the selected native modules and the manager with a verified Keycloak login on a new Cozystack 1.8.0 cluster. Two cleanroom execute runs failed. Subsequent recovery actions produced useful evidence, including a successful manager login, but they are outside the single-command acceptance boundary.

The final snapshot is recorded in `final-snapshot.json`. The three VMs are powered on and Ready with 12 vCPU each. The manager is deployed and was authenticated successfully before the rolling CPU recovery. The post-reboot Keycloak login could not yet be confirmed; the manager route responds with an OIDC redirect while Keycloak is recovering. ComputePlane and the child Monitoring path remain unready.

## Acceptance inputs

| Item | Value |
| --- | --- |
| Source | `https://github.com/homelab-lm/cozy-modules` |
| Acceptance PR | [#82](https://github.com/homelab-lm/cozy-modules/pull/82), open at the time of this report |
| First and second execute input | `590279882901b243879d86f3b9d1c2a7dc0a3172` |
| Input tag | `manager-v0.3.0-cleanroom.5` |
| Recovery publication tag | `manager-v0.3.0-cleanroom.6` from `2c1576df0568a0ffb690c2a16165ed3908cd8db4` |
| Final candidate | `93d882e808f43bd9e3c24a38bf454ec133ebb0a6`, tag `manager-v0.3.0-cleanroom.8`, GitHub Actions workflow `51142435652`, both artifacts published, 125 tests passed |
| Current live profile | `operaciones/cozy-modules-cleanroom-retry/profile.json` |
| Next-candidate profile | `operaciones/cozy-modules-cleanroom-retry/profile-next.json`, separately pinned to the `.8` package and manager image |
| Cozystack target | New Cozystack `1.8.0` cluster at `https://10.0.91.150:6443` |
| Selected modules | Ingress, Monitoring, Etcd, ComputePlane, SeaweedFS, NFS CSI, Velero, Gateway, Hubble, Keycloak, OpenTelemetry, and KEDA |
| Manager package reference | `oci://ghcr.io/homelab-lm/cozy-modules@sha256:73db7045f5fcbfd7ba0202b70d657f46c04e3dd52b968278bdcd8ea30df07105` |
| Manager image | `ghcr.io/homelab-lm/cozy-modules-manager@sha256:c42d6255e3526d6cd08af59823e2f9e06499fdb60d84bb39a28e338f3140e3c2` |
| Recovery chart version | `0.3.0+aa973a4d7827` |

The `.8` candidate is not asserted to be the live manager. Its separately pinned package and image references are recorded only in `profile-next.json`.

The cleanroom cluster is separate from `cozy-vlab-dell`. The original laboratory was not modified by either cleanroom attempt.

## Precondition actions outside the measured command

These actions were required to create the cleanroom and its declared inputs. They are deliberately separate from the Cozy Modules execution result.

1. Provisioned the cleanroom Talos VMs and foundation, including new PKI, the Cozystack 1.8.0 base installation, LINSTOR data pools, `local` and `replicated` StorageClasses, MetalLB, ingress TLS, and Talos OIDC trust.
2. Created the profile-referenced Secrets and the manager namespace before execution. The GitHub package credential was read-only. The GitHub sudo verification code supplied by the owner was used only to create that limited credential.
3. Corrected the local Secret-creation script input handling, retried the MetalLB prerequisite wait, and waited for delayed base reconciliation. These occurred before the measured second execution.
4. Moved VM `9201`'s 60 GiB boot disk from `local-lvm` to NVMe after checking its identity and available capacity. This was a foundation action before native module execution.
5. Replaced only VM IDs `9201`, `9202`, and `9203` after the owner authorized the retry. No VM or workload from `cozy-vlab-dell` was changed.

## Measured cleanroom executions

| Run | Duration | Result | Evidence |
| --- | ---: | --- | --- |
| First execute | `2063.011 s` | Failed during SeaweedFS readiness. The first concrete provisioner failure was insufficient replicated storage capacity for the original 100 GiB data disks. | `../cozy-modules-cleanroom/evidence/execute.json` |
| Second execute | `3610.629 s` | Failed after applying native operations when the resource-version guarded OpenTelemetry child Tenant patch conflicted. The subsequent recovery exposed an invalid OpenTelemetry `tracingStorages` schema that omitted required fields. | `execute.json`, `native-recovery.json` |

The second execution applied native operations for Ingress, Monitoring, Etcd, ComputePlane, SeaweedFS, NFS CSI package enablement, Velero package enablement, Gateway, Hubble, Keycloak, and the OpenTelemetry child Tenant plus root Monitoring patch. It intentionally skipped the NFS and Velero manifest templates and Gateway and Keycloak external runbooks. Those skipped operations remain manual by design and were not silently applied.

## Actions taken after the two attempts

These are actual post-failure actions. Their existence is why the strict one-command objective remains incomplete.

1. Ran the post-failure native continuation for OpenTelemetry and KEDA. It completed the deferred child Tenant patch and KEDA package enablement. `native-recovery.json` records a successful continuation, not a cleanroom acceptance.
2. Corrected the OpenTelemetry tracing storage recipe after the API accepted the patch but the Monitoring Helm release rejected the list replacement. The recovery values use `mode: cluster`, `retentionPeriod: 14d`, `storage: 5Gi`, and `storageClassName: replicated`.
3. Ran manager recovery more than once. The earlier attempts recorded the privilege gate and Keycloak user password-synchronization condition. They are preserved as `manager-recovery-privilege-gate.json` and `manager-recovery-user-condition.json`.
4. Corrected the manager TLS material and repeated the OIDC verification. The first manager recovery recorded a ready manager and ready Keycloak resources but timed out waiting for the login endpoint. The later login verification succeeded with HTTP `200`, principal `cleanroom-admin`, and `authMode: trusted-proxy` at `2026-12-22T18:50:37Z`.
5. Reissued the manager CA and leaf certificate with the same key, strict AKI/SKI and `keyUsage` extensions, then patched the three named TLS/CA Secret consumers. This produced the verified HTTP `200` manager login.
6. Applied the safe root OpenTelemetry schema correction, confirmed the manager before waiting on the privileged artifact, and waited for the bootstrap user `PasswordSynced` condition.
7. Stopped and retried two bounded recovery waits. Restarted the manager rollout, rescheduled one stateless CoreDNS pod, and replaced a LINSTOR controller to preserve rolling readiness during recovery.
8. The owner authorized increasing only the three new test VMs from 8 vCPU to 12 vCPU each. The change is a rolling shutdown/start. All three were finally Ready with 12 vCPU. ACPI reboot of cp03 timed out, so Talos shutdown and Proxmox startup were used. All three were cordoned/uncordoned, and the two subsequent restarts used the successful Talos shutdown procedure.

Host performance sampling was corrected during recovery. The original `75–79` reading was the `idle` column, not iowait. The raw samples show R630 at `2–6%` iowait and R640 at `11–16%` iowait. Slow etcd `fdatasync` operations and timeouts remain real observations and require final convergence evidence.

No cleanup, replacement, or mutation of the original `cozy-vlab-dell` cluster was performed.

## What is demonstrated

- The second run's preflight passed its selected configuration, Secret metadata/key checks, and read-only Cozystack 1.8.0 foundation checks.
- The manager package was recoverably installed in `cozy-modules-system` with one ready replica, a ready Keycloak client, and a password-synchronized bootstrap user.
- A real Keycloak authorization-code login reached the manager identity endpoint with HTTP `200` after the TLS correction.
- The native continuation recorded successful application of the remaining OpenTelemetry and KEDA operations. KEDA's HelmRelease later reached Ready.
- The final candidate was published from `93d882e808f43bd9e3c24a38bf454ec133ebb0a6` with 125 passing tests. Publication does not prove cleanroom runtime convergence.

## What remains unproven

- A single clean command completing all requested native modules and the manager without post-failure recovery.
- Final readiness for the child Monitoring path and ComputePlane workloads. The CPU request shortage was corrected by raising the VMs to 12 vCPU. Child Monitoring continues recovering after two replicated PVCs became pending during the rolling restart, and ComputePlane requires a settled CR condition plus Ready nested deployment and Cilium HelmRelease.
- A successful login after the rolling CPU recovery. The earlier verified HTTP 200 is retained, but the final Keycloak route temporarily returned HTTP 503.

## Evidence index

- First failed run: `../cozy-modules-cleanroom/evidence/execute.json`
- Second failed run: `execute.json`
- Second-run verification record: `verification-second.json`
- Native recovery: `native-recovery.json`
- Manager recovery: `manager-recovery.json`
- Final successful login evidence: `manager-login.json`
- Manager gate evidence: `manager-recovery-privilege-gate.json` and `manager-recovery-user-condition.json`
- Published recovery artifact: `workflow-publication-recovery.json`
- Cleanroom setup and retry context: `START.md` and `INITIAL-PLAN.md`

## Final observed resource state

Snapshot at 2026-12-22T19:16:57Z: 3/3 nodes Ready with 12 vCPU each, 99/129 HelmReleases Ready, 34/36 PVCs Bound, and the manager HelmRelease and deployment Ready. The remaining two PVCs are `tenant-cleantracing/alerta-db-1` and `tenant-cleantracing/grafana-db-1`. KEDA and the root OpenTelemetry collector and store are Ready, with child `otel-traces` reporting a Ready replica. The child Monitoring HelmRelease and ComputePlane nested runtime are not Ready. The native root probes report eleven healthy modules, with ComputePlane unhealthy, and the additional child Monitoring gate prevents calling all OpenTelemetry readiness complete.

Final allocated capacity is 36 vCPU, 72 GiB configured RAM, 180 GiB system disks and 760 GiB data disks, 940 GiB virtual in total. VM 9201 (R630) has 60 GiB boot and 220 GiB data on NVMe, VM 9203 (R630) has 60 GiB boot on local-lvm and 220 GiB data on NVMe, VM 9202 (R640) has 60 GiB boot and 320 GiB data on NVMe. The sampled physical host allocation was approximately 59.5 GiB across the six thin-provisioned virtual disks (R630 41.3 GiB and R640 18.2 GiB). Available host RAM was 83 GiB and 103 GiB respectively. Physical usage is a point-in-time sample, not a reservation or maximum.

Before the rolling CPU change, the manager login succeeded with HTTP 200. After reboot, an explicit bounded login check timed out; the manager returned 302 and the Keycloak issuer route returned 503 while its pods were restarting. The cluster is left powered on, with no further recovery mutations requested.

Final evidence: `final-snapshot.json`, `manager-login-after-cpu.json`, `cpu-readiness-blocker.txt`, `workflow-publication-final-candidate.json` and `profile-next.json`.

## Read-only follow-up after rolling recovery

At 2026-12-22T19:19:44Z, the retry cluster had 3/3 Ready nodes at 12 vCPU each, 117/129 Ready HelmReleases, and 36/36 Bound PVCs. The manager login was verified again at 19:19:50Z with HTTP 200 and principal `cleanroom-admin`. ComputePlane remains unhealthy under the stronger native probes and the `cleantracing` child Monitoring releases are not Ready. No infrastructure changes were made for this follow-up. The two failed measured cleanroom executions remain the acceptance result.
