# Tiny GPU endpoint

This is a temporary OpenAI-compatible endpoint for proving a real CUDA forward
pass. It binds loopback by default, requires a bearer token, and serializes the
PyTorch output with detach, CPU transfer, and item conversion before JSON
encoding.

On the GPU guest:

    export COZY_ENDPOINT_TOKEN=$(openssl rand -hex 32)
    python3 gpu/providers/tiny_gpu_endpoint.py --model tiny-gpu-linear

Use an SSH tunnel from the consumer host:

    ssh -N -L 8000:127.0.0.1:8000 user@gpu-guest

Then create a private mode-0600 token file and call the consumer:

    python -m gpu.providers.openai_consumer \
      --execute \
      --allow-loopback-http \
      --endpoint http://127.0.0.1:8000/v1 \
      --model tiny-gpu-linear \
      --credential /private/path \
      --prompt "Reply healthy." \
      --max-tokens 8

The returned content must begin with gpu-forward=. Capture CUDA device evidence
separately from the guest and destroy the rental through the lifecycle owner
after the consumer test.
