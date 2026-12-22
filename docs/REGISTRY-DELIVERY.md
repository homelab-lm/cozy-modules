# Private registry delivery

The Cozystack package artifact and the manager container image have separate OCI lifecycles.

## Package artifact

The existing private Distribution registry already serves Cozystack package artifacts through `registry-miguel.cozy-vlab-dell.10-0-91-190.nip.io`. Publish a reviewed source revision with the private Docker configuration and the development CA outside this repository:

```sh
export DOCKER_CONFIG=/secure/path/registry-config
export SSL_CERT_FILE=/secure/path/development-root-ca.pem
cozypkg validate /path/to/release --helm-lint
cozypkg push oci://registry-miguel.cozy-vlab-dell.10-0-91-190.nip.io/homelab/cozy-modules:v0.2.0 \
  --path /path/to/release --source https://github.com/homelab-lm/cozy-modules \
  --revision <reviewed-git-commit> --helm-lint --reproducible
```

Record the returned artifact digest and pin it on the OCIRepository before creating the privileged Package. Connecting a package source alone must not install the manager.

## Manager image

Build the image before publication and record the emitted image digest. A local non-mutating export is useful when registry trust has not been verified:

```sh
docker buildx build --platform linux/amd64 \
  --output type=oci,dest=cozy-modules-manager-amd64.oci.tar .
```

The first v0.2.0 image was built as linux/amd64 from source commit
`39b35200afe5123eb8411d58fcbc28c5150f9406`, saved with `docker save --platform linux/amd64`,
and pushed through the pinned Linux crane container with the private auth
directory and development CA mounted read-only. The published image digest is
`sha256:54d1e746fbc4a356245a13bcdc0f4239289fa37fcc060622949cd3cee700bd86`.
Docker Desktop's trust settings were unchanged. This avoids insecure registry
options and does not depend on a personal GitHub package token.

The chart accepts `manager.imagePullSecrets` for private image authorization.
The original Dell profile pinned the manager to `cozy-vlab-cp03` because that
was the only node with the development CA required by the private registry.
That made the manager placement-specific and prevented a clean installation on
another cluster. The chart and current delivery profile use a GHCR image
published by the release workflow over standard HTTPS, so no Talos
`RegistryTLSConfig` or node selector is required. If the GHCR package is kept
private, create the named image-pull Secret before applying the profile.

For a new installation, provision the named registry, OIDC client, cookie and
emergency Secret references from an authorized store. The delivery profile
contains names only. Apply the profile as `spec.components.manager.values`
of the `homelab.cozy-modules` Package, using its current resource version and a
server-side dry-run first. The native Keycloak operator reconciles the client.
The OIDC endpoint uses the root HTTPS ingress; Basic emergency access is a
separate private port-forward to `service/cozy-modules-emergency`.

GitHub Actions can publish to GHCR using the workflow's `packages: write` permission. The current local GitHub credential lacks the `packages` scope, so local GHCR publication is not a release path.

The manager chart includes the scoped tenant-root Cilium egress policy.
Configure the Ingress controller selector through
`networkPolicy.cilium.ingressControllerSelector` before applying the profile.
It permits only controller traffic to the manager on TCP 4180. Chart 0.3.0 sets the NGINX response buffer
for OIDC cookies and configures both manager deployments to use the projected
service account token through a token-file kubeconfig. No credentials are
embedded in that ConfigMap. The container image remains unchanged.
