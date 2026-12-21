# Storage runtime evidence

Date: 2026-12-21

## SeaweedFS

`tenant-root/seaweedfs` reached `Ready=True` after enabling the native tenant flag. The installation created the expected root BucketClasses and BucketAccessClasses.

An isolated `storage-smoke` Bucket with a dedicated user completed S3 put, list, get, and delete. The bucket was removed after the test. The endpoint certificate chain is not trusted by the local AWS CLI, so the test used a client-only certificate verification exception. This confirms object storage behavior and leaves endpoint trust distribution as a follow-up.

The existing development root CA at `cozy-vlab-dell/evidence/platform/development-root-ca.pem` validates the internal S3 endpoint. An unauthenticated HTTPS request returned `403` with curl certificate verification result `0`, which proves TLS trust and expected access control behavior. S3 clients should be configured with this CA instead of disabling certificate verification.

## Velero

The official `cozystack.velero` release was already installed. A dedicated `velero-backups` Bucket and a `cozy-seaweedfs` BackupStorageLocation were configured. The location reached `Available`.

Two isolated backup paths were exercised:

- Filesystem backup completed with 18 of 18 items and a 28-byte payload. Its initial restore demonstrated that excluding the related persistent volume leaves the restored PVC pointing to a removed volume.
- CSI-aware backup completed with 62 of 62 items. Its restore created a new LINSTOR volume from the restored snapshot, restored the ConfigMap, and started the restored pod. The source and restored payload checksum matched: `de3b21779f4524eb4c73f69785d189df3e97c37e5737ae2fe0e794e95eaba625`.

The isolated namespaces, PVCs, pods, restores, backup CRs, test S3 bucket, backup archives, and Kopia test repository were removed after verification. The dedicated backup Bucket and BackupStorageLocation remain.

The platform-managed `cozy-default` BackupStorageLocation initially reported `Unavailable` because its S3 client did not trust the development CA. The BSL is owned by the native backup strategy chart and backs the `cozy-default` BackupClass. A `cozy-s3-development-ca` Secret in `cozy-velero` now supplies `objectStorage.caCertRef` for both BSLs. Both `cozy-default` and `cozy-seaweedfs` reported `Available` after validation, and the test BSL no longer uses `insecureSkipTLSVerify`.

The v1.8 native backup strategy values contain `backupStorage.endpointCASecretName`, but the `velero-bsl.yaml` template does not render that value into `caCertRef`. The direct BSL field is standard Velero configuration and currently works. A later forced native chart upgrade must be checked for preservation, or the upstream template should gain the CA reference before treating this as durable platform configuration.

## NFS CSI

The official `cozystack.nfs-driver` package, HelmRelease, and `nfs.csi.k8s.io` CSIDriver reached `Ready`.

An isolated NFS fixture was removed after testing. It established two requirements before claiming RWX runtime support:

- The CSI controller runs in a host context that cannot resolve an in-cluster Service DNS name for the NFS server. Use a reachable address from the CSI hosts.
- The disposable upstream NFS server could not start kernel `nfsd` on the Talos node. Use an approved external NFS export or a tested user-space NFS server.

An Ubuntu VM export remains deferred. The existing VM recipe is designed for guest services and does not establish a tested NFS route reachable from CSI host contexts without selecting an external network design. Creating a disposable guest before that routing contract exists would not prove the NFS CSI path.

On 2026-12-21 the R640 check found VM ID `9199` unused, approximately 650 GiB free on `cozy-vlab-nvme`, and no response or ARP entry for the candidate VLAN 91 addresses `.182`, `.183`, `.184`, `.187`, `.188`, or `.189`. The host did not have a cached official Ubuntu cloud image. The VM trial was intentionally not created because the agreed bounded test requires a verified cached source image rather than downloading an unverified image during a storage test.

No production NFS export, workload, disk, or existing volume was changed.
