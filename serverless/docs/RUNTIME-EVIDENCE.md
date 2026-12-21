# Runtime evidence

Date: 2026-12-21

The following isolated test ran against the Cozystack laboratory management
cluster. It created a uniquely named namespace with the
cozy-modules.io/test=serverless label and requested deletion when complete.

## Knative Serving

- Controller image reported version 1.24.2.
- Kourier was the configured ingress class.
- A Knative Service using the pinned Hello World image became Ready.
- A request sent to the Kourier Service ClusterIP with the route Host header
  returned Hello Cozy Modules!.

The generic namespace DNS suffix did not resolve the Kourier Service from the
test pod. The test therefore uses the live Service ClusterIP and an explicit
Host header. This is an environment observation, not a public-route claim.
After a successful request, the revision Deployment reached zero desired
replicas during the configured idle window. The uniquely labelled test
namespace was deleted and its disappearance was verified.

## KServe

- Controller image reported KServe 0.21.0 in Standard deployment mode.
- The cluster had no ClusterServingRuntime, so the test created a namespaced
  sklearn ServingRuntime.
- The CPU Iris InferenceService became Ready.
- A request to the predictor Service ClusterIP returned two predictions,
  [1, 1].

KServe ingress creation is disabled in the live configuration. The ready
status URL was not externally routed and returned 404 through Kourier. The
runtime proof uses the predictor Service instead. This verifies CPU inference
only.

## KEDA

- The official cozystack.keda Package with the default variant reconciled Ready.
- Its HelmRelease and the operator, admission webhook, and metrics API
  Deployments became Ready.
- A disposable RabbitMQ queue received one message.
- A KEDA ScaledObject became Ready and Active, then scaled a worker Deployment
  from zero to one replica.
- Purging the queue returned the Deployment from one replica to zero after the
  configured cooldown.

The laboratory DNS does not resolve the generic cluster.local suffix. The
disposable ScaledObject therefore used the RabbitMQ Service ClusterIP after
recording the failed DNS lookup. This did not modify any platform DNS,
networking, or application configuration.
