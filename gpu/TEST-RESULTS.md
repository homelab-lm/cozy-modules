# GPU provider smoke results

Date: 2026-12-21. Live resource identifiers and timestamps are retained only in
the ignored private journal. Every created resource was deleted and final
provider inventories were empty.

| Provider | Lifecycle | CUDA model forward pass | Result |
|---|---|---|---|
| Vast.ai | Create, reach running, delete, and reconcile deletion passed | Earlier command, SSH and custom-port paths failed. Exact-offer recheck fixed the top-10 false-stale condition. The final `args` entrypoint route ran a PyTorch CUDA `Linear` model forward pass and returned its numeric result over the actual published port mapping. | Passed |
| RunPod | One capacity rejection and four short labeled Pod attempts all terminated and reconciled | A PyTorch CUDA `Linear` model forward pass completed through a random HTTPS proxy path. | Passed |

The RunPod test used an RTX 4090 advertised at USD 0.34 per hour. Vast used
RTX 3060 and RTX 3090 offers advertised between USD 0.056 and USD 0.172 per
hour. The aggregate test time was only minutes and remained below the
authorized USD 20 cap per provider.

## Final provider evidence

The successful Vast resource was instance `67192266`, an RTX 3090 advertised
at USD 0.1587 per hour. Its `args` entrypoint started a PyTorch CUDA
`Linear` model service on port 8000. The runner fetched the random one-use path
through Vast's actual assigned port mapping, parsed the numeric forward-pass
result, destroyed the exact instance, and confirmed it absent in a fresh list.
The random path was never persisted.

The successful RunPod resource was Pod `qc676ngijw8gte`, an RTX 4090 advertised
at USD 0.34 per hour. The runner received the numeric result from the same
small CUDA model through its random HTTPS provider-proxy path, terminated the
exact Pod, and confirmed it absent in a fresh list.

The current Cozystack Dell laboratory still exposes zero allocatable GPUs. Its
GPU Operator and HAMi tests remain pending dedicated local hardware.
