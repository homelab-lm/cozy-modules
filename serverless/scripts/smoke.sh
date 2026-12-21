#!/usr/bin/env bash
set -euo pipefail

namespace="${MODULES_NAMESPACE:-cozy-modules-serverless-test-$(date +%s)}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
kourier_ip="$(kubectl -n kourier-system get service kourier -o jsonpath='{.spec.clusterIP}')"

cleanup() {
  kubectl delete namespace "$namespace" --ignore-not-found --wait=false
  kubectl wait --for=delete "namespace/$namespace" --timeout=2m
}

trap cleanup EXIT

kubectl create namespace "$namespace"
kubectl -n "$namespace" apply -f "$root/serverless/fixtures/knative-service.yaml"
kubectl -n "$namespace" wait --for=condition=Ready service.serving.knative.dev/hello --timeout=5m

knative_host="$(kubectl -n "$namespace" get service.serving.knative.dev/hello -o jsonpath='{.status.url}' | sed -E 's#https?://##')"
kubectl -n "$namespace" run knative-request --image=curlimages/curl:8.12.1 --restart=Never \
  --command -- curl --fail --silent --show-error -H "Host: $knative_host" "http://$kourier_ip"
kubectl -n "$namespace" wait --for=jsonpath='{.status.phase}'=Succeeded pod/knative-request --timeout=90s
kubectl -n "$namespace" logs knative-request

kubectl -n "$namespace" apply -f "$root/serverless/fixtures/kserve-iris.yaml"
kubectl -n "$namespace" wait --for=condition=Ready inferenceservice.serving.kserve.io/iris --timeout=10m

kserve_host="$(kubectl -n "$namespace" get inferenceservice.serving.kserve.io/iris -o jsonpath='{.status.url}' | sed -E 's#https?://##')"
kubectl -n "$namespace" run kserve-request --image=curlimages/curl:8.12.1 --restart=Never \
  --command -- curl --fail --silent --show-error -H "Host: $kserve_host" -H "Content-Type: application/json" \
  --data '{"inputs":[{"name":"input-0","shape":[2,4],"datatype":"FP32","data":[[6.8,2.8,4.8,1.4],[6.0,3.4,4.5,1.6]]}]}' \
  "http://$kourier_ip/v2/models/iris/infer"
kubectl -n "$namespace" wait --for=jsonpath='{.status.phase}'=Succeeded pod/kserve-request --timeout=90s
kubectl -n "$namespace" logs kserve-request
