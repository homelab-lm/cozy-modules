# Install Cozy Modules on a new cluster

## Requirements

- A fresh, supported Cozystack 1.8.0 cluster and a working `kubectl` context.
- Python 3.11+, Helm, `kubectl`, `talosctl`, OpenSSL, and SSH aliases for the three test VMs and the DHCP lease reader.
- Private bootstrap inputs outside this repository in `$COZY_CLEANROOM_SECRETS_DIR`: `talos/{talosconfig,kubeconfig,node1.private.yaml,node2.private.yaml,node3.private.yaml}` and `pki/{ghcr-read.private,ca-v2.crt,wildcard-v2.crt,wildcard.key}`. Keep this directory mode `0700`; private files should be `0600`. Never add it to Git.

## Prepare and apply

1. Rebuild the isolated Talos and Cozystack base from its protected snapshot with `python3 scripts/cleanroom/bootstrap.py --secrets-dir "$COZY_CLEANROOM_SECRETS_DIR" --execute --reset-existing`. It checks VM identity and rollback snapshots, waits for all three Talos APIs, and requests Talos shutdown followed by a two-minute `qm stop`/restart fallback only for an unresponsive test VM. It then wipes only `STATE`, `EPHEMERAL`, `ETCD`, and `/dev/sdb` in test VMs 9201–9203, and verifies boot order `scsi0;ide2`.
2. Wait for platform prerequisites with `python3 scripts/cleanroom/prepare-base.py --secrets-dir "$COZY_CLEANROOM_SECRETS_DIR"`.
3. Power off with Talos, snapshot, and restart only the test VMs: `python3 scripts/cleanroom/snapshot-base.py --name core-replica-YYYYMMDD --talosconfig "$COZY_CLEANROOM_SECRETS_DIR/talos/talosconfig" --execute`. After two minutes, `qm stop` is used only for a test VM that did not stop.
4. Prepare Secret inputs with `python3 scripts/cleanroom/prepare-secrets.py --secrets-dir "$COZY_CLEANROOM_SECRETS_DIR"`. It server-side dry-runs Secret admission and waits for the lineage webhook before writing. It accepts only v2 CA and wildcard certificates with AKI/SKI and verifies the chain and matching private key.
5. Run `python3 -m cozy_modules preflight --profile profiles/acceptance/core.json --kubeconfig "$COZY_CLEANROOM_SECRETS_DIR/talos/kubeconfig"`.
6. Run `scripts/apply --profile profiles/acceptance/core.json --kubeconfig "$COZY_CLEANROOM_SECRETS_DIR/talos/kubeconfig" --execute`. Review `verification.json`; success requires every selected module Ready and manager OIDC login HTTP 200. Modules whose dependencies have finished wait for readiness at the same time, four by default; pass `--max-parallel 1` to apply them one by one. Hubble always runs alone because it restarts Cilium on every node. The result lists when each module started and became Ready under `native.timings`.

Add `--no-wait` to `--execute` to get the prompt back at once. The command checks the profile and prerequisites, leaves the same apply running in a detached process on this machine, and prints its process ID, a log file, and a result file. Follow it with `python -m cozy_modules status --live --kubeconfig <path>`; the final result is written to the result file and to `verification.json`. The detached apply stops if this machine sleeps or shuts down. Run apply again to resume: modules already installed are skipped. A second `--no-wait` for the same cluster is refused while the first is still running.

## Disable reviewed modules

Dry-run is the default. For an approved group, repeat `--module` once per module:

```sh
python3 -m cozy_modules disable --profile profiles/acceptance/core.json \
  --kubeconfig "$COZY_CLEANROOM_SECRETS_DIR/talos/kubeconfig" \
  --module keda --module nfs-csi --module hubble \
  --module gateway --module opentelemetry
```

Inspect the reverse-dependency report, then add `--execute` to permit changes. Execution removes the allowlisted bundle entries of KEDA and NFS CSI in one platform change, deletes their Package resources without waiting for the platform HelmRelease, and waits for the owned HelmReleases and workloads to disappear. After the other selected modules are disabled, it waits for `cozystack-platform` to be Ready on a generation newer than the one read before the change, deletes again any of those Packages the platform re-created, and verifies no selected-module PVCs or retained volumes remain. The cleanroom OpenTelemetry disable removes only its `vtstorage-generic` trace PVCs after the StatefulSet is gone. A healthy module outside the requested shutdown set blocks removal of a dependency it still uses.

Velero shutdown is refused. Cozystack 1.8.0 emits `cozystack.velero` with its system bundle on the full variants because `backupstrategy-controller` depends on it, so the platform re-creates the Package on every upgrade: removing it from `bundles.enabledPackages` and deleting the Package is undone by the next platform change. Removing Velero for good needs `bundles.disabledPackages` and a decision about the backup controllers, which this tool does not make.

A shutdown is also refused while a live HelmRelease outside the selection depends on a release it removes. Pass `--allow-platform-dependents` to accept that such a release stops reconciling; the result lists them under `platformDependents`.

In the core acceptance profile, keep ingress enabled while SeaweedFS remains enabled; SeaweedFS depends on ingress. Disable ingress only after its active dependents have been retired.

## Known limits

- ComputePlane and child-tenant Monitoring are untested. The acceptance profile enables OpenTelemetry on root Monitoring only.
- GPU cleanup is disabled. The production profile is not populated.
- Shutdown of etcd, SeaweedFS, Monitoring, and Keycloak is refused because their data requires a manual retention and recovery plan. Velero shutdown is refused because the platform owns that package. Other persistent data also requires manual review before shutdown.
- NFS CSI, Velero, Gateway, and Keycloak can report adjunct manifest or external-runbook operations as skipped while their native module readiness is Ready; those operations are not claimed as applied by `apply`.
- The test VMs share NVMe pools with `cozy-vlab-dell`. Rollback, snapshot, and bootstrap give their disks limits of 1500 IOPS and 100 MB/s; without limits their boot caused five Raft elections in that lab.
- Cleanroom preparation depends on a private external input directory and the documented SSH aliases. Do not use these scripts against `cozy-vlab-dell`.
- If acceptance fails, run `scripts/cleanroom/rollback-base.py --name <snapshot> --talosconfig "$COZY_CLEANROOM_SECRETS_DIR/talos/talosconfig" --execute` to restore only the test VMs before retrying.
