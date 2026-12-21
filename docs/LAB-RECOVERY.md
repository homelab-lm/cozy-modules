# Lab control-plane capacity incident

During the December 21, 2026 module campaign, the management API VIP intermittently timed out. Direct probes to the first two control planes returned HTTP 200 and both Talos etcd services were healthy. The third control plane had approximately 189 MiB available RAM out of its original 12 GiB allocation; its kubelet and etcd health checks timed out. Other workers briefly became NotReady while access through the VIP was interrupted. New shared platform changes were paused.

The R640 Proxmox host had over 116 GiB of available memory, including over 54 GiB free on NUMA node 1. VM 9103 (`cozy-vlab-cp03`) was cordoned and resized from 12,288 MiB to 24,576 MiB. The existing four vCPUs, NUMA host node, and preferred policy were retained; `numa0.memory` was updated to match the new allocation. An ACPI shutdown timed out, so Talos performed its normal drain and graceful shutdown. The stopped VM was then started under the new configuration. No forced power-off was used.

Recovery checks:

- The API VIP and both other control planes returned HTTP 200 during the planned restart.
- The existing dashboard and private module manager remained reachable in sampled checks.
- Proxmox reported VM 9103 running with the new memory and matching NUMA configuration.
- Talos detected approximately 24 GiB RAM and healthy etcd/kubelet services.
- Kubernetes returned all eleven management nodes Ready; CP03 was uncordoned.

When replicating this lab with the additional modules, size the control-plane VMs against observed system memory, including the networking stack and operators. CP03's measured resize is a lab infrastructure change, not a physical server RAM inventory change.
