# Live Vast inference evidence

Date: 2026-12-21

A temporary Vast Docker GPU rental exposed a disposable authenticated
OpenAI-compatible endpoint for model tiny-gpu-linear. The handler required
CUDA and returned a PyTorch Linear forward value after converting the tensor
to a Python scalar.

Two authenticated requests passed:

1. The direct consumer verified the Models response and called Chat
   Completions.
2. LiteLLM 1.89.0 ran as a temporary local gateway and forwarded the same
   OpenAI-compatible request.

Both returned the same content:

    gpu-forward=-0.238930

The provider endpoint used a temporary HTTP transport and a disposable bearer.
The direct consumer used its explicit insecure-test option with a
non-sensitive prompt. The LiteLLM gateway bound only loopback and stopped
after the request. No provider URL, token, SSH detail, endpoint port, or
credential file is recorded here.

This verifies a real GPU Linear model forward through a direct client and an
OpenAI-compatible LiteLLM gateway. It does not establish an external
production endpoint, demonstrate LLM text generation, or validate a VM guest
path.
