# Talos OIDC prerequisite

## Purpose

This runbook configures the three Talos control planes to trust the external
Keycloak issuer before the Cozystack OIDC feature is enabled.

Issuer:

```text
https://keycloak.cozy-vlab-dell.10-0-91-190.nip.io/realms/cozy
```

The JWT authenticator accepts the `kubernetes` audience, maps
`preferred_username` as the username claim, and maps `groups` as the groups
claim. Usernames retain the issuer URL prefix that Kubernetes applies for a
non-email username claim. Groups have an empty prefix.

## Talos v1.14 configuration model

Talos v1.14 uses `KubeAuthenticationConfig` for OIDC. Its
`jwt[].issuer.certificateAuthority` field is the supported equivalent of the
legacy kube-apiserver `oidc-ca-file` argument. The CA is also installed with a
`TrustedRootsConfig` document for host-level TLS trust.

The legacy `KubeAPIServerConfig.extraVolumes` shape is not accepted by the
v1.14 typed configuration API. Do not add an unused CA mount or legacy
`oidc-*` arguments. Kube-apiserver rejects those arguments when structured
authentication configuration is active.

## Reproducible artifact

The live patch is maintained in the Talos project as `oidc-private-ca.yaml`.
It contains only the issuer settings and the public development root CA. The
Talos `values.yaml` and control-plane template also render the same
`KubeAuthenticationConfig` and `TrustedRootsConfig` so a future full
configuration render preserves the OIDC trust configuration.

Private per-node MachineConfig backups and dry-run output live outside this
repository. Never commit Talos machine configs, kubeconfigs, tokens, keys, or
private evidence.

## Safe application sequence

1. Confirm every Kubernetes node is Ready, `/readyz` returns `ok`, and both
   the root and ComputePlane EtcdClusters report available quorum.
2. Capture a private MachineConfig backup for one control plane.
3. Run `talosctl patch machineconfig --dry-run --mode=no-reboot` with the
   patch against that node.
4. Apply the patch with `--mode=no-reboot`.
5. Wait for the VIP and direct API endpoint to recover, then verify all three
   control-plane nodes and management etcd before continuing.
6. Repeat for the next control plane. Do not patch two control planes at once.
7. Enable the Cozystack platform OIDC feature only after all three structured
   authentication configurations are verified.

## Verified laboratory result

On 2026-12-21, CP01, CP02, and CP03 each reported one configured JWT issuer,
the expected audience and claims, and a non-empty public CA bundle. Their
Talos etcd services were Running and Healthy. The management VIP and every
direct control-plane API port recovered after the sequential updates, all 11
Kubernetes nodes were Ready, and the root and ComputePlane EtcdClusters were
Available and not Degraded.

CP02 briefly owned the Layer 2 API VIP while its kube-apiserver reloaded, so
the VIP was temporarily unavailable even though the two other API servers
remained reachable directly. The serial sequence allowed it to recover before
CP03 changed.

## References

- [Cozystack OIDC setup](https://cozystack.io/docs/v1.8/operations/oidc/enable_oidc/)
- [Cozystack private CA guidance](https://cozystack.io/docs/v1.8/operations/oidc/self-signed-certificates/)
- [Talos structured authentication configuration](https://pkg.go.dev/github.com/siderolabs/talos/pkg/machinery%40v1.14.7/config/types/k8s)
