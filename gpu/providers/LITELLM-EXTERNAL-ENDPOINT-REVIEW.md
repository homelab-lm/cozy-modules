# LiteLLM external endpoint review

The CozyLLM LiteLLM chart currently uses LiteLLM 1.89.0. Its runtime model
configuration can point at an OpenAI-compatible backend through model URL and
API key fields.

Two chart constraints block a secure external Vast registration today:

1. The public values schema accepts only model URLs beginning with http.
   Provider proxy endpoints should use HTTPS.
2. A model API key is rendered into a ConfigMap. A protected provider key must
   be mounted from a Secret instead.

The direct consumer in openai_consumer.py is the initial proof path because it
reads the provider token from a private file and never persists it in the
cluster. A future CozyLLM change should add an HTTPS URL schema and a
model-level Secret reference, then prove a LiteLLM gateway request in a
dedicated tenant before exposing the backend to Open WebUI.

KServe Standard is not used as a proxy for the remote endpoint. It remains the
in-cluster model serving path.
