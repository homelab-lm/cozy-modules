#!/usr/bin/env bash
set -euo pipefail

namespace="${MODULES_NAMESPACE:-cozy-modules-serverless-test-$(date +%s)}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
kourier_ip="$(kubectl -n kourier-system get service kourier -o jsonpath='{.spec.clusterIP}')"
created=false

cleanup() {
  if [[ "$created" != true ]]; then
    return
  fi
  owner="$(kubectl get namespace "$namespace" -o jsonpath='{.metadata.labels.cozy-modules\.io/test}' 2>/dev/null || true)"
  if [[ "$owner" != "serverless" ]]; then
    printf 'Refusing to delete namespace without the serverless ownership label: %s\n' "$namespace" >&2
    return
  fi
  kubectl delete namespace "$namespace" --ignore-not-found --wait=false
}

trap cleanup EXIT

kubectl create namespace "$namespace"
kubectl label namespace "$namespace" cozy-modules.io/test=serverless
created=true
kubectl -n "$namespace" apply -f "$root/serverless/fixtures/knative-service.yaml"
kubectl -n "$namespace" wait --for=condition=Ready service.serving.knative.dev/hello --timeout=5m

knative_host="$(kubectl -n "$namespace" get service.serving.knative.dev/hello -o jsonpath='{.status.url}' | sed -E 's#https?://##')"
kubectl -n "$namespace" run knative-request --image=curlimages/curl@sha256:88a9abad9d958340e48564f9bdcdaa29916a2984be59314da709f8bbc0eef6f7 --restart=Never \
  --command -- curl --fail --silent --show-error -H "Host: $knative_host" "http://$kourier_ip"
kubectl -n "$namespace" wait --for=jsonpath='{.status.phase}'=Succeeded pod/knative-request --timeout=90s
kubectl -n "$namespace" logs knative-request

kubectl -n "$namespace" apply -f "$root/serverless/fixtures/kserve-iris.yaml"
kubectl -n "$namespace" wait --for=condition=Ready inferenceservice.serving.kserve.io/iris --timeout=10m

kserve_ip="$(kubectl -n "$namespace" get service iris-predictor -o jsonpath='{.spec.clusterIP}')"
kubectl -n "$namespace" run kserve-request --image=curlimages/curl@sha256:88a9abad9d958340e48564f9bdcdaa29916a2984be59314da709f8bbc0eef6f7 --restart=Never \
  --command -- curl --fail --silent --show-error -H "Content-Type: application/json" \
  --data '{"inputs":[{"name":"input-0","shape":[2,4],"datatype":"FP32","data":[[6.8,2.8,4.8,1.4],[6.0,3.4,4.5,1.6]]}]}' \
  "http://$kserve_ip/v2/models/iris/infer"
kubectl -n "$namespace" wait --for=jsonpath='{.status.phase}'=Succeeded pod/kserve-request --timeout=90s
kubectl -n "$namespace" logs kserve-request
