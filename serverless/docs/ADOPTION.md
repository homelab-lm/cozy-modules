# Knative and KServe adoption

The laboratory contains Knative Serving 1.24.2 with Kourier and KServe 0.21.0
in Standard deployment mode. Neither controller has a matching official
Cozystack Package in the live inventory. Treat them as adopted components.

Before changing either controller, record its installation manifests, source,
chart or release owner, images, CRDs, namespaces, configuration, and rollback
procedure. Do not deploy a second controller or replace the existing CRDs.

KServe currently has no ClusterServingRuntime. The isolated smoke test uses a
namespaced ServingRuntime, so it does not change global model selection.

The CPU fixture is pinned to the amd64 KServe sklearnserver digest
`sha256:0c370444e4afa20d8f46e902707d14c5e3296033552cb50ad1cc666ef11e9f0a`.
It downloads the public Iris model from
`gs://kfserving-examples/models/sklearn/1.0/model`. The downloaded
`model.joblib` SHA-256 was
`0c673a18a06df47f5d3e2a982f4279915657a887061d1641be13ff240b61afb3`
when the fixture was verified.

The current KServe configuration has ingress creation disabled. Its status URL
is therefore not an externally routed endpoint. The smoke test calls the
disposable predictor Service by ClusterIP and records this limitation.

KServe Standard mode does not provide scale-to-zero. Use Knative for HTTP
serverless applications and KServe Standard for CPU or GPU inference where a
predictable Deployment is desired. KServe Knative mode requires a separate
adoption decision.
