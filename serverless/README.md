# Serverless modules

This directory governs serverless components in the Cozystack laboratory.

| Module | Ownership | Activation |
| --- | --- | --- |
| KEDA | Official Cozystack package | Platform package list |
| Knative Serving | Adopted existing installation | Inventory and test only |
| KServe | Adopted existing installation | Inventory and test only |

Knative and KServe already run in the laboratory. Their installation source,
version and rollback path must be recorded before any upgrade or replacement.
The smoke script creates only a disposable namespace and deletes it on exit.

Run metadata tests with:

    python3 -m unittest discover -s tests

Run runtime checks with:

    KUBECONFIG=/path/to/kubeconfig serverless/scripts/smoke.sh

The KServe check is CPU-only. It verifies a local ServingRuntime and an Iris
model request. It does not demonstrate GPU inference.
