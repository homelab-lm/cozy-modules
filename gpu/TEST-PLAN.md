# GPU module test plan

## Shared rules

Each paid test uses a `cozy-modules-` label, a single GPU, a maximum 50 GiB
container disk, a maximum 60-minute TTL, and independent USD 20 provider caps.
The runner records only provider, resource ID, start and end timestamps, hourly
price, test result, and deletion confirmation. Tokens, SSH endpoints, and model
credentials never enter the journal or Git.

## Vast.ai

1. List existing instances and preserve every pre-existing ID.
2. Search an on-demand, verified, single-GPU offer below the hourly cap.
3. Create one labeled instance with `cancel_unavail` set.
4. Poll only the created ID with a bounded timeout.
5. Run `nvidia-smi` and a short CUDA Python expression.
6. Destroy only the recorded created ID in a `finally` path.
7. Re-list resources and confirm the ID is gone.

## RunPod

1. List existing Pods and preserve every pre-existing ID.
2. Query the current GPU catalog and select one available single-GPU Pod below
   the hourly cap.
3. Create one labeled Pod with `stopAt` and an idempotency key.
4. Poll only that Pod until ready or timeout.
5. Run `nvidia-smi` and a short CUDA Python expression through the assigned
   execution channel.
6. Terminate only the recorded created ID in a `finally` path.
7. Re-list Pods and confirm the ID is absent.

## Local Cozystack

1. Inventory PCI devices, IOMMU groups, firmware virtualization settings, and
   selected GPU ownership mode before installation.
2. Install GPU Operator only on a dedicated non-production GPU host.
3. Confirm the allocatable device resource on that node and execute CUDA.
4. For VM passthrough, prove a guest receives a whole device.
5. For HAMi, use a tenant Kubernetes cluster and prove two quota-constrained
   pods share a GPU. Do not combine HAMi with management-cluster container mode.

## Endpoint integration

After a provider passes its lifecycle test, register only its authenticated
endpoint metadata in the inference routing layer. A CozyLLM, LiteLLM, or KServe
consumer must complete a real request before the endpoint is marked available.
