# Vast VM and CUDA runtime results

The VM tests used isolated, time-bounded leases. Provider IDs and hourly rates
are recorded here without credentials. Every lease is removed after its test.

| Resource | Configuration | USD/hour | Result |
|---|---|---:|---|
| `67214532` | Manual KVM CLI image, RTX 3090, 40 GiB | 0.19926 | Reached running. Guest SSH rejected the registered key. Removed. |
| `67215407` | Manual KVM CLI image, RTX 3090, 40 GiB | 0.28519 | Reached running. Guest SSH rejected the registered key. Removed. |
| `67216647` | Manual KVM CLI image with newly generated RSA key, RTX 3090, 40 GiB | 0.19926 | Provider API confirmed the exact RSA key attached. Guest SSH offered that key and the guest rejected it. Removed. |
| `67217835` | Official Ubuntu 22.04 CLI VM template, RTX 3090, 130 GiB | 0.32685 | Reached running. Guest SSH still rejected the attached RSA key. Removed. |
| `67218027` | Docker CUDA fallback attempt | 0.15556 | Endpoint handler failed serialization. Removed. |
| `67218984` | Docker CUDA fallback retry | 0.15556 | Endpoint handler did not complete. Removed. |
| `67220187` | Official Ubuntu Desktop VM template, RTX 3090, 75 GiB | 0.21028 | Authenticated NoVNC reached a real Ubuntu Desktop. Guest evidence confirmed user `user`, PID 1 `systemd`, RTX 3090 with 24,576 MiB, and preinstalled Tailscale. The mapped guest SSH endpoint was fingerprint-verified and repaired through the desktop terminal. It then ran disposable K3s, GPU Operator and HAMi proofs. Removed. |
| `67220423` | Docker CUDA fallback, RTX 3090, 40 GiB | 0.16815 | Authenticated OpenAI-compatible endpoint passed `/v1/models` and a CUDA linear forward request. Temporary HTTP transport with a throwaway token. Removed. |

The manual KVM guest failures do not establish a Cozystack local GPU capability.
The successful Desktop VM is standalone K3s on a Vast Ubuntu guest, outside the
Dell management cluster and Cozystack tenant wiring.

## Standalone GPU and HAMi proof

The Desktop VM installed K3s v1.37.4+k3s1 with the NVIDIA GPU Operator v26.7.3.
It retained the VM NVIDIA driver, enabled the NVIDIA toolkit, and exposed one
`nvidia.com/gpu` resource. The operator CUDA validator executed a vector-add of
50,000 elements with 196 blocks of 256 threads and reported success.

HAMi 2.11.1 replaced the NVIDIA device plugin after its GPU Operator counterpart
was disabled. Two concurrent Pods, `hami-a` and `hami-b`, each requested 8,192
MiB and a 40 percent GPU-time quota. Both were scheduled by `hami-scheduler` onto the same
physical RTX 3090. Their allocation annotations matched the same device and
their containers reported `CUDA_DEVICE_MEMORY_LIMIT_0=8192m`,
`CUDA_DEVICE_SM_LIMIT=40`, the HAMi preload library, and 8,192 MiB through
`nvidia-smi`. GPU core limits are HAMi's approximate GPU-time throttle. CUDA
kernel computation was verified by the preceding GPU Operator validator; no
additional CUDA kernel, saturation benchmark or over-limit allocation was run
inside the two HAMi pods.

## Cleanup and spend bound

All Vast VM and Docker rental IDs in this document were destroyed and a final
provider inventory returned zero instances. Temporary SSH keys, endpoint token
files, lease journals and independent reaper processes were removed from the
worktree. Every lease used a per-resource 90-minute or shorter deadline and a
rate below USD 0.44/hour. The conservative sum of the individual VM and Docker
lease ceilings is approximately USD 2.31 before taxes, below USD 20. Actual
elapsed billing is lower, and the final provider inventory and key listing
confirmed zero instances and zero temporary SSH keys.

The Desktop VM's preinstalled Tailscale remained disconnected from the private
tailnet; the verified mapped guest SSH service supplied the automation path.

The Docker endpoint was bearer-authenticated temporary HTTP only. It accepted no
sensitive prompts, passed direct OpenAI-compatible and LiteLLM consumer tests,
and was destroyed immediately afterward.
