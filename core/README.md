# Core modules

These modules describe tenant-scoped Cozystack services. They do not replace
official charts or activate infrastructure by themselves. An approved change
window reconciles the desired tenant values and then records runtime evidence.

| Module | Control | Current lab state |
| --- | --- | --- |
| ingress | `Tenant` flag | Enabled in `tenant-root` |
| monitoring | `Tenant` flag | Enabled in `tenant-root` |
| etcd | `Tenant` flag | Disabled in `tenant-root` |
| computeplane | `Tenant` flag | Disabled in `tenant-root` |

Tenant Kubernetes clusters in Cozystack 1.8 create their own control-plane
etcd. The `etcd` module is only for workloads that explicitly need the shared
tenant service.

Run the metadata test from the repository root:

```sh
python3 -m unittest tests.test_core_module_metadata
```
