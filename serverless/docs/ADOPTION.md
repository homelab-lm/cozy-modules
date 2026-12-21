# Knative and KServe adoption

The laboratory contains Knative Serving 1.24.2 with Kourier and KServe 0.21.0
in Standard deployment mode. Neither controller has a matching official
Cozystack Package in the live inventory. Treat them as adopted components.

Before changing either controller, record its installation manifests, source,
chart or release owner, images, CRDs, namespaces, configuration, and rollback
procedure. Do not deploy a second controller or replace the existing CRDs.

KServe currently has no ClusterServingRuntime. The isolated smoke test uses a
namespaced ServingRuntime, so it does not change global model selection.

KServe Standard mode does not provide scale-to-zero. Use Knative for HTTP
serverless applications and KServe Standard for CPU or GPU inference where a
predictable Deployment is desired. KServe Knative mode requires a separate
adoption decision.
