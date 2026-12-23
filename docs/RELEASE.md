# Private OCI release

Publish a version from the reviewed Git commit, with the official Cozystack 1.8.0 `cozypkg` and compatible Flux CLI available. Configure registry authentication and trusted CA outside this repository. The manager is an administrator package, with a scoped ServiceAccount and a ClusterIP service.

```sh
stage=$(mktemp -d)/release
python3 scripts/stage-package.py "$stage"
cozypkg validate "$stage" --helm-lint
cozypkg push "oci://REGISTRY/homelab/cozy-modules:VERSION" \
  --path "$stage" --source https://github.com/homelab-lm/cozy-modules \
  --revision "$(git rev-parse HEAD)" --helm-lint --reproducible
```

Never reuse an existing release tag. The GitHub release workflow builds the manager image first, then passes its immutable digest into staging so the OCI package and acceptance profiles point at the same image. Record both returned digests, connect the new OCI repository with registry authentication and CA trust, and verify its materialized revision before creating `homelab.cozy-modules`. The manager requires an existing Secret named `cozy-modules-admin` in `cozy-modules-system`, with its password in the `password` key. Do not commit this Secret or publish the service directly to the internet.

The UI shows module metadata and real resource observations. It can prepare enablement/disablement plans and apply selected native non-destructive enables. Changes affecting workload data, platform networking/authentication, GPU ownership, external billing, and destructive uninstall remain explicit module procedures. The initial lab release downloads a pinned, checksum-verified Kubernetes client in its init container, requiring outbound HTTPS to `dl.k8s.io`. A ClusterIP and deny-ingress NetworkPolicy keep the interface private; use a Kubernetes port forward on the authenticated administrator machine. Rollback uses the prior tested OCI digest and configuration; record and review platform changes independently of manager deployment.
