# GPU provider smoke results

Date: 2026-12-21. Live resource identifiers and timestamps are retained only in
the ignored private journal. Every created resource was deleted and final
provider inventories were empty.

| Provider | Lifecycle | CUDA model forward pass | Result |
|---|---|---|---|
| Vast.ai | Create, reach running, delete, and reconcile deletion passed | Command API returned HTTP 400. A later SSH probe returned no expected result. The documented custom-port retry was rejected before resource creation with `invalid_args`. Exact-offer recheck fixed the earlier top-10 false-stale condition. A high-reliability RTX 3090 then reached `running` in `ssh_proxy` mode, but its PyTorch CUDA forward pass did not return the expected result. | Runtime proof pending |
| RunPod | One capacity rejection and four short labeled Pod attempts all terminated and reconciled | A PyTorch CUDA `Linear` model forward pass completed through a random HTTPS proxy path. | Passed |

The RunPod test used an RTX 4090 advertised at USD 0.34 per hour. Vast used
RTX 3060 offers advertised near USD 0.056 per hour. The aggregate test time was
only minutes and remained below the authorized USD 20 cap per provider.

The current Cozystack Dell laboratory still exposes zero allocatable GPUs. Its
GPU Operator and HAMi tests remain pending dedicated local hardware.
