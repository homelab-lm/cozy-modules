# Cozy Modules

Infrastructure lifecycle management for Cozystack 1.8.0. The project reuses the official Cozystack packages, maintains independent module configuration, and integrates local and external GPU providers. Application catalog packages remain in a separate repository.

See [the execution plan](EXECUTION-PLAN.md) for scope, dependencies, and verification gates.

## Local checks

The module manager is a Python standard-library CLI. It plans changes and
observes declared resources. It does not apply a Kubernetes change.

```sh
python -m cozy_modules validate --catalog . --profile profiles/laboratory.json
python -m cozy_modules plan --catalog . --profile profiles/laboratory.json --operation enable
python -m cozy_modules status --catalog . --snapshot tests/fixtures/status.json
```
