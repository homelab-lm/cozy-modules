# Laboratory acceptance summary

The versioned module inventory covers 17 infrastructure components and five GPU provider paths. The [verification matrix](../verification.json) records functional evidence independently of live resource readiness. The manager package is privately reachable through the administrator port forward, and the private application Marketplace remains a separate repository and lifecycle.

## Functional results

| Area | Evidence |
|---|---|
| Core | Ingress/Monitoring baseline, TLS-authenticated Etcd write/read/remove, ComputePlane worker and workload smoke. [Core evidence](../core/RUNTIME-EVIDENCE.md) |
| Storage | SeaweedFS S3 CRUD and trusted TLS; Velero CSI backup/restore with matching payload checksum and a CA-trusted backup location. [Storage evidence](../storage/RUNTIME-EVIDENCE.md) |
| Network | Root Gateway HTTPS route and isolated Hubble allowed/denied policy flows. [Gateway evidence](../networking/gateway/EVIDENCE.md), [Hubble guide](../networking/hubble/README.md) |
| Observability | Root OpenTelemetry trace ingestion and VictoriaTraces sampled-span query. [Trace evidence](../observability/opentelemetry/EVIDENCE.md) |
| Serverless | Real KEDA queue scaling, Knative HTTP and idle scale-to-zero, KServe CPU Iris inference. [Serverless evidence](../serverless/docs/ADOPTION.md) |
| External GPU | RunPod RTX 4090 real CUDA model-forward test; Vast instance lifecycle tested, inference attempts did not reach a verified result. [Provider evidence](../gpu/TEST-RESULTS.md) |
| Administration | Authenticated manager inventory of all 22 entries and guarded native enable proposals. [Release candidate evidence](RELEASE-EVIDENCE.md) |

## Open verification gates

- Hardware: BootBox PXE, NVIDIA GPU Operator, HAMi, Cozystack bare-metal GPU, Ubuntu GPU, and Proxmox GPU access await the approved physical equipment.
- NFS CSI: installed and Ready; RWX awaits an export reachable from CSI nodes. The attempted kernel NFS fixture exposed the lab host DNS and kernel-service constraints.
- Vast: the rental lifecycle and safe cleanup are verified. A real CUDA result still requires a provider-compatible runtime/offer.
- Tenant Gateway attachment and shared child-tenant tracing require their own scoped tests. Root Gateway routing and central trace collection are already verified.
- Keycloak: native packages and database deployment reached Ready. The official realm and full OIDC authentication require the final control-plane/private CA and platform configuration verification.

## Operational adjustments

The campaign corrected the Cilium Hubble peer DNS domain to `cozy.local`, configured CA trust for the backup locations, and increased the CP03 VM from 12 GiB to 24 GiB while preserving NUMA placement and etcd quorum. [Control-plane recovery](LAB-RECOVERY.md)

The external GPU experiments stayed within the independent USD 20 limits. Final provider list queries found zero Vast instances and zero RunPod Pods. Provider billing can settle after resource termination, so inventory and lease cleanup are the authoritative immediate checks.
