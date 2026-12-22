# Private registry delivery

The Cozystack package artifact and the manager container image have separate OCI lifecycles.

## Package artifact

The existing private Distribution registry already serves Cozystack package artifacts through `registry-miguel.cozy-vlab-dell.10-0-91-190.nip.io`. Publish a reviewed source revision with the private Docker configuration and the development CA outside this repository:

```sh
export DOCKER_CONFIG=/secure/path/registry-config
export SSL_CERT_FILE=/secure/path/development-root-ca.pem
cozypkg validate /path/to/release --helm-lint
cozypkg push oci://registry-miguel.cozy-vlab-dell.10-0-91-190.nip.io/homelab/cozy-modules:v0.2.0 \
  --path /path/to/release --source file:///path/to/release \
  --revision v0.2.0@sha256:<source-digest> --helm-lint --reproducible
```

Record the returned artifact digest and pin it on the OCIRepository before creating the privileged Package. Connecting a package source alone must not install the manager.

## Manager image

Build the image before publication and record the emitted image digest. A local non-mutating export is useful when registry trust has not been verified:

```sh
docker buildx build --platform linux/amd64 \
  --output type=oci,dest=cozy-modules-manager-amd64.oci.tar .
```

Push only from an environment whose container runtime trusts the development CA and whose Docker configuration has registry credentials. `SSL_CERT_FILE` configures command-line clients such as `cozypkg`; Docker Desktop and Talos containerd need their own per-registry CA trust configuration. Do not use global insecure-registry settings.

The chart accepts `manager.imagePullSecrets` for private image authorization. The Talos nodes must trust the registry CA before a manager Pod can pull an image from this private endpoint. Configure that trust through the coordinated Talos configuration workflow, then prove an image pull on a disposable workload before installing the manager Package.

GitHub Actions can publish to GHCR using the workflow's `packages: write` permission. The current local GitHub credential lacks the `packages` scope, so local GHCR publication is not a release path.
