# Core runtime evidence

Date: 2026-12-21

## Scope

This evidence covers the approved activation of the root tenant `etcd` and
`computeplane` flags in the Cozystack laboratory. It excludes BootBox because
no isolated physical PXE host was assigned.

## Applied configuration

The existing `tenant-root/tenant-root` HelmRelease was patched through the
native tenant values path with these additions:

```yaml
etcd: true
computeplane: true
```

The existing root values for Ingress, Monitoring, SeaweedFS, scheduling, and
resource quotas were preserved.

## Etcd

- `tenant-root/etcd` installed successfully.
- The generated `Etcd` application reported Ready.
- The `etcd` EtcdCluster reported `Available=True` and `Degraded=False`.
- Three etcd member pods were Running and Ready.
- Three 4 GiB LINSTOR-backed member PVCs were Bound.
- A disposable key completed an authenticated etcdctl put, get, and delete
  cycle through the in-cluster TLS client service. The key was absent after the
  delete check.

During the concurrent Cilium reconciliation, the HelmRelease temporarily
reported `Ready=False` because its monitoring scrape dependency was waiting for
the Victoria Metrics Operator. Cilium, the dependency chain, and the Etcd
HelmRelease later returned Ready.

## ComputePlane

- `tenant-root/computeplane`, `computeplane-cluster`, and the default `md0`
  node-pool HelmReleases installed successfully.
- The generated ComputePlane application reported Ready.
- Its dedicated EtcdCluster reported `Available=True` and `Degraded=False`.
- The ComputePlane control-plane deployment reached two available replicas.
- The default `md0` pool began at zero workers and created a KubeVirt worker
  only after a pending workload requested capacity.

### Disposable workload test

1. Accessed the ComputePlane API through a temporary local port-forward.
2. Created the `cozy-modules-cp-test` namespace inside ComputePlane.
3. Created `readiness-test` with 50m CPU and 64Mi memory requests.
4. Observed the KubeVirt worker reach Kubernetes Ready.
5. Observed `readiness-test` reach one Ready and Available replica.
6. Deleted the test namespace and confirmed it no longer existed.

The autoscaler requested additional workers while the test deployment rolled
out. The test namespace is gone. It converged at three Ready workers. This is
the ComputePlane baseline after activation: its pinned ingress controller had
three running replicas spread across the worker pool, alongside the required
Cilium, CSI, DNS, metrics, certificate, and connectivity services. The third
worker was therefore not retained by the deleted test workload.

## Remaining gates

- Do not expose the internal ComputePlane admin kubeconfig or its API service.
- Keep BootBox at static configuration review until a dedicated provisioning
  VLAN and approved physical test machine are available.
