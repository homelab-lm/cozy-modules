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
