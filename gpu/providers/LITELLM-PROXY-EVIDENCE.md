# LiteLLM protocol evidence

Date: 2026-12-21

LiteLLM 1.89.0 with its proxy dependencies ran as a temporary local process.
It accepted an authenticated OpenAI Chat Completions request and forwarded one
authenticated request to a temporary local OpenAI-compatible backend. The
completion was healthy.

The test used only loopback addresses, fixed test-only credentials held in
process memory, and a temporary process. It did not create a Vast rental,
modify the cluster, or use a real provider credential.

Command:

    uv run --no-project --python 3.13 --with 'litellm[proxy]==1.89.0' \
      python gpu/providers/scripts/litellm_proxy_smoke.py

Result:

    {"backendRequests": 1, "completion": "healthy", "status": 200}

This proves LiteLLM can proxy the protocol required by the external consumer.
It does not prove a live Vast endpoint until that endpoint is available and an
authenticated request succeeds.
