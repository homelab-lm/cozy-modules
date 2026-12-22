# Vast inference consumer

This consumer calls an already running OpenAI-compatible inference endpoint.
It does not create rentals, configure firewall rules, register a Kubernetes
node, or expose a provider credential.

## Contract

The provider endpoint must expose HTTPS, the OpenAI v1 Models endpoint, and
the OpenAI v1 Chat Completions endpoint. The serving model must be returned by
the Models response before a completion request is sent. Store the bearer token
in a private file with mode 0600 outside this repository.

Preview a request without network access:

    python -m gpu.providers.openai_consumer \
      --endpoint https://provider.example/v1 \
      --model serving-model

Run the bounded consumer check after the rental owner supplies a short-lived
endpoint and credential file:

    python -m gpu.providers.openai_consumer \
      --execute \
      --endpoint https://provider.example/v1 \
      --model serving-model \
      --credential /private/path \
      --prompt "Reply with the word healthy." \
      --max-tokens 8

The output contains the provider response ID, selected model, and completion
content. It omits the endpoint token.

For a temporary external HTTP endpoint, the consumer requires the explicit
allow-insecure-http test flag. Use that only with a disposable bearer,
non-sensitive prompt, and an endpoint scheduled for removal. HTTPS remains the
default requirement.

## Cozystack consumers

The current laboratory has CozyLLM application definitions for LiteLLM, vLLM,
and Open WebUI, but no deployed instance of those applications. LiteLLM's
present form describes Kubernetes-service vLLM backends, so external Vast
routing needs an explicit adapter change and a dedicated isolated runtime test.
KServe Standard serves models in-cluster and does not proxy arbitrary
OpenAI-compatible remote endpoints.

Until a LiteLLM adapter is implemented and tested, this direct client is the
consumer proof. It validates the provider's authenticated OpenAI-compatible
contract without adding any external endpoint to tenant configuration.

## Local LiteLLM protocol smoke

The following test starts LiteLLM 1.89.0 as a local process with a temporary
OpenAI-compatible backend. It proves the proxy protocol and bearer-token
forwarding without creating a provider rental or modifying the cluster:

    uv run --no-project --python 3.13 --with 'litellm[proxy]==1.89.0' \
      python gpu/providers/scripts/litellm_proxy_smoke.py
