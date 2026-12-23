# Cleanroom installation acceptance

Target: Cozystack 1.8.0 on three fresh Talos VMs, one complete environment profile and pre-created Secrets. The measured command is `./scripts/apply --profile /absolute/profile.json --kubeconfig /absolute/kubeconfig --execute` from a clean checkout. Existing `cozy-vlab-dell` resources are never mutated.

## Candidate

- Source commit `590279882901b243879d86f3b9d1c2a7dc0a3172`.
- Private GHCR workflow run [51105813617](https://github.com/homelab-lm/cozy-modules/actions/runs/51105813617), image and package jobs passed.
- Manager image digest `sha256:032d0d5a68afcb0edcc1f3fae14edf3f0803e2dc0ee9893ebfe0b5f98e3cf810`.
- Package artifact digest `sha256:f70dcea1af37da30e9665e94daeecafa43bf5ca7ae8abf96d5598b67f27f3370`.
- 114 unit tests passed, workflow package validation and GitHub PR checks passed.
- Live negative preflight correctly rejected an absent Secret; a successful native server dry-run left all six root module flags false and no manager Package installed.

## Attempt 1 — failed

On 2026-12-22, the first measured command ran for **2063.011 seconds**. Ingress, Monitoring, Etcd, and ComputePlane reached their declared readiness probes. The SeaweedFS flag was patched, but its module did not reach `Ready` within 1200 seconds. LINSTOR returned `ResourceExhausted`: there were fewer than two eligible pools with 10 GiB free for a replicated database PVC. Three 100 GiB raw data disks were insufficient for the native default PVC footprint. The manager was never installed and no login was tested by this attempt. The complete machine-readable result is retained in `verification.json`.

There were zero manual writes during the measured command. The fresh-platform bootstrap, storage setup, TLS and Secret preparation, and a user-approved GitHub sudo confirmation were completed before it. The owner subsequently authorized replacing the failed three VMs with larger data disks for a fresh acceptance run. The old laboratory stayed running.

## Core profile retry — incomplete

The root-only core profile passed preflight at `b622dfcedcf99bcf2549319a9b20fc3340bd8e23`. One measured execute ran for `1657.492 s`; all 11 selected native modules and the manager deployment reached Ready, and Keycloak identity resources reported Ready/PasswordSynced. Login verification timed out. Read-only diagnosis found that Python/OpenSSL strict certificate validation rejected the base CA because it lacked an Authority Key Identifier. The existing v2 CA and wildcard leaf validate correctly and the cleanroom setup scripts now reference them locally.

The run evidence is in `verification.json`. After failure, the VMs were rolled back to `core-base`; `9201` remained unreachable while `9202` and `9203` responded. All three test VMs were stopped. Raft term moved from `942` at `2026-12-22T23:44:56Z` to `945` at `2026-12-23T00:37:09Z`; the protected lab was not modified. No second apply run started within the two-hour limit. PR #82 remains a draft.

## Attempt 2 — failed

The owner authorized recreating the same three cleanroom VMs. Fresh PKI and a distinct management-cluster identity were used. The second base reached 98/98 Ready HelmReleases, zero PVCs, all six root module flags false, no manager Package, and three ZFS pools with 730.6 GiB free raw space. The filled profile SHA-256 was `0d97546f328d6c67b1a58aaa12d2198d99b65a1ad430db3a290392850070fc9b`.

The second measured command ran for **3610.629 seconds**. It overcame the first storage failure and reached declared readiness for Ingress, Monitoring, Etcd, ComputePlane, SeaweedFS, NFS CSI, Velero, Gateway, Hubble and Keycloak. It applied the root OpenTelemetry Monitoring patch and created the empty `cleantracing` child Tenant. The subsequent guarded child Tenant patch failed with a resourceVersion conflict while its controller was reconciling it. No manager instance or login was reached. The recorded attempt includes all completed operations and the explicit conflict. There were zero manual cluster writes during the measured run.

A separate read-only observation found the ComputePlane application reporting `Ready=True` but `WorkloadsReady=False` because its nested control-plane API had not become operational. This observation must not be confused with the chart-level readiness of the native module.
