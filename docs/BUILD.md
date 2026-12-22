# Manager image build

The manager image is built for `linux/amd64`, the current Cozystack lab architecture. It contains the verified `kubectl` binary and all Python dependencies before the image is published. Startup does not download tools or Python packages.

```sh
docker buildx build --platform linux/amd64 --load --tag cozy-modules-manager:local .
docker run --rm --network=none --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=32m --user 10001:10001 \
  --entrypoint kubectl cozy-modules-manager:local version --client
```

The release workflow builds the same source for the target architecture, pushes only after review, records the resulting digest, and supplies that digest through chart values. Package publication and registry credentials remain coordinator actions.
