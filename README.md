# Cozy Modules

Infrastructure lifecycle management for Cozystack 1.8.0. The project reuses the official Cozystack packages, maintains independent module configuration, and integrates local and external GPU providers. Application catalog packages remain in a separate repository.

See [the execution plan](EXECUTION-PLAN.md) for scope, dependencies, and verification gates.

The administrator manager is published independently from application Marketplace cards. It displays native and external module state, reads the current cluster through scoped RBAC, and provides a reviewed change preview. See [release instructions](docs/RELEASE.md), [candidate runtime evidence](docs/RELEASE-EVIDENCE.md), and the [functional verification matrix](verification.json). Use the private administrator port forward rather than an anonymous public endpoint.

## Local checks

The module manager provides planning, preflight and explicit native apply.

```sh
python -m cozy_modules validate --catalog . --profile profiles/laboratory.json
python -m cozy_modules plan --catalog . --profile profiles/laboratory.json --operation enable
python -m cozy_modules status --catalog . --snapshot tests/fixtures/status.json
```

## Clean installation

Start with a Cozystack 1.8.0 cluster, its storage and ingress foundation,
an explicit kubeconfig, an environment profile including `delivery`, and
the Secrets referenced by that profile. Publish the reviewed commit with
the manager release workflow and use its immutable image and package digests.

```sh
python -m cozy_modules preflight --profile /path/to/profile.json --kubeconfig /path/to/kubeconfig
python -m cozy_modules apply --profile /path/to/profile.json --kubeconfig /path/to/kubeconfig
./scripts/apply --profile /path/to/profile.json --kubeconfig /path/to/kubeconfig --execute
```

The default apply sends server-side dry-run native patches and describes the
manager package installation. Execute mode waits for native readiness, connects
the pinned package, installs its manager, and verifies the declared Keycloak
bootstrap account. It appends the result and duration to `verification.json`.
External runbooks and manual backend manifests are reported separately.
The wrapper creates an isolated Python environment from the hash-pinned lockfile.
The Cozystack 1.8 Tap API consumes the pre-created registry Secret in-cluster,
so a local registry login and local package publisher are not prerequisites.
