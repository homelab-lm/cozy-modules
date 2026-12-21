# Storage modules

These module definitions reference official Cozystack components. They do not copy or replace upstream charts.

See [runtime evidence](RUNTIME-EVIDENCE.md) for the current lab checks and explicit NFS prerequisites.

## Lifecycle rules

- Enable SeaweedFS through the tenant flag, then wait for the generated service to become Ready before creating buckets.
- Enable the NFS driver before creating a StorageClass. The NFS server, export, access policy, and data retention policy remain explicit environment inputs.
- Configure Velero with an isolated bucket and BackupStorageLocation. A Helm release reporting Ready is not backup evidence. The acceptance test includes an actual restore.
- A removal proposal must report dependent buckets, backup locations, PVCs, data retention behavior, and restoration evidence. It must never remove persistent data automatically.
