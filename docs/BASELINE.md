# Lab execution baseline

Recorded on December 21, 2026, before the module activation campaign.

| Check | Observed |
|---|---|
| Kubernetes context | `admin@cozy-vlab-dell` |
| Nodes | 11 Ready of 11 |
| HelmReleases | 134 Ready of 134 |
| PersistentVolumeClaims | 21 Bound of 21 |
| Tenant namespaces | `tenant-root`, `tenant-labsmoke`, `tenant-mktaicards`, `tenant-mktpaascards` |
| Assignable GPUs | Zero |
| Root services | Ingress and Monitoring active |
| Serverless controllers | Knative Serving 1.24.2, KServe 0.21.0 running |
| Backup infrastructure | Velero running, no BackupStorageLocation found |
| External providers | Vast.ai and RunPod authenticated read-only requests HTTP 200; RunPod had zero Pods |

Existing user workloads, storage claims and current dashboard access are the regression baseline. Shared runtime changes are serialized by the coordinator. Test rental budgets are USD 20 per provider; verify termination of all resources created during each test. Local GPU and physical PXE testing is deferred until suitable hardware is attached.

The baseline establishes the observed state at the start of execution; individual functional tests are documented in their module reports.
