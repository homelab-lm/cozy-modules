# Laboratory acceptance summary

The versioned module inventory covers 17 infrastructure components and five GPU provider paths. The [verification matrix](../verification.json) records functional evidence independently of live resource readiness. The manager package is privately reachable through the administrator port forward, and the private application Marketplace remains a separate repository and lifecycle.

## Functional results

| Area | Evidence |
|---|---|
| Core | Ingress/Monitoring baseline, TLS-authenticated Etcd write/read/remove, ComputePlane worker and workload smoke. [Core evidence](../core/RUNTIME-EVIDENCE.md) |
| Storage | SeaweedFS S3 CRUD and trusted TLS, Velero CSI backup/restore with matching payload checksum, two CA-trusted backup locations, and real NFSv4 CSI RWX shared data using a temporary lab VM. [Storage evidence](../storage/RUNTIME-EVIDENCE.md) |
| Network | Root and inherited-tenant Gateway HTTPS routes, tenant attachment denial, isolated Hubble allowed/denied policy flows, and live Grafana flow metrics. [Gateway evidence](../networking/gateway/EVIDENCE.md), [Hubble guide](../networking/hubble/README.md) |
| Observability | Root and native child shared-central OpenTelemetry trace ingestion, scoped child query, and cross-tenant denial. [Trace evidence](../observability/opentelemetry/EVIDENCE.md), [Native tenant proof](../core/monitoring/README.md) |
| Identity | Official Keycloak `cozy` realm and administrator `miguel` verified using HTTPS authorization-code login. Dashboard browser session returned HTTP 200, four tenants and 132 repository entries. OIDC tokens reached Kubernetes nodes, tenant namespaces, taps and package APIs. [Talos prerequisite](../security/keycloak/talos-oidc.md) |
| Serverless | Real KEDA queue scaling, Knative HTTP and idle scale-to-zero, KServe CPU Iris inference. [Serverless evidence](../serverless/docs/ADOPTION.md) |
| External GPU | RunPod RTX 4090 and Vast RTX 3090 both passed real CUDA model-forward tests. A later Vast Docker RTX 3090 endpoint returned the same CUDA inference value through direct OpenAI and local LiteLLM clients. An Ubuntu Desktop VM on Vast also ran standalone K3s, NVIDIA GPU Operator and HAMi on its passed-through RTX 3090. [Provider evidence](../gpu/TEST-RESULTS.md), [External inference proof](../gpu/providers/LIVE-VAST-INFERENCE-EVIDENCE.md) |
| Provisioning | Official Smee served DHCP, TFTP and iPXE HTTP on a private virtual network hosted by a Lenovo. [PXE rehearsal](../hardware/bootbox/PXE-REHEARSAL.md) |
| Administration | Authenticated manager inventory of all 22 entries and guarded native enable proposals. [Release candidate evidence](RELEASE-EVIDENCE.md) |

## Final pre-release lab audit

The management context reports 11/11 nodes Ready, 159/159 HelmReleases Ready, and 36/36 PVCs Bound. Root reports all six native tenant modules (Ingress, Monitoring, SeaweedFS, Etcd, ComputePlane and Gateway). Both Velero backup locations are Available. The only campaign namespace still present is `cozy-modules-system` itself. Three Released trial PV records await CSI reclamation after the native Monitoring trial; the original bound claims and workloads are healthy. Temporary NFS VM 9199 and its disks were independently verified absent. Coolify and Dokploy remained healthy in the regression checks, and the original dashboard is reachable using the verified Keycloak login.

## Open verification gates

- Physical BootBox PXE, native Cozystack management and tenant GPU paths, Ubuntu local GPU and Proxmox GPU access await the approved physical equipment. Smee PXE services, standalone remote Ubuntu GPU Operator and HAMi fractional allocation have separate runtime evidence.
- NFS CSI has a verified direct-IP RWX path. Production still needs a selected persistent NFS export and its access policy; the disposable test VM is removed after the test.
- Native `Tenant.monitoring: true` and `tracingCentral: true` generated the correct collector and policies. The full independent child Monitoring stack and the three pending CSI reclamations require sufficient eligible storage capacity.

## Operational adjustments

The campaign corrected the Cilium Hubble peer DNS domain to `cozy.local`, configured CA trust for the backup locations, and increased the CP03 VM from 12 GiB to 24 GiB while preserving NUMA placement and etcd quorum. [Control-plane recovery](LAB-RECOVERY.md)

The external GPU experiments stayed within the independent USD 20 limits. Final provider list queries found zero Vast instances and zero RunPod Pods. Provider billing can settle after resource termination, so inventory and lease cleanup are the authoritative immediate checks.
