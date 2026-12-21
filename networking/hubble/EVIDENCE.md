# Hubble runtime evidence

Recorded against `admin@cozy-vlab-dell` on December 21, 2026.

| Check | Result |
|---|---|
| Cilium agents | 11 Ready |
| Cilium HelmRelease | Ready after the Hubble upgrade |
| Hubble Relay | Deployment Available with one replica |
| Hubble UI | Deployment Available with one replica |
| Agent status | Hubble and metrics reported healthy by `cilium status` |
| Peer connections | Relay connected with mutual TLS to all 11 node peers |
| Flow metrics | `hubble_flows_processed_total` exposed forwarded and dropped TCP, UDP, and ICMP flow series |
| Allowed policy flow | HTTP smoke client returned the echo response and Hubble recorded `INGRESS ALLOWED` and `FORWARDED` |
| Denied policy flow | Blocked client timed out and Hubble recorded `INGRESS DENIED` and `Policy denied DROPPED` |

The first rollout used the upstream peer-service suffix `cluster.local`, which did not match this lab's `cozy.local` DNS suffix. Relay therefore received no peer addresses and Cilium stayed in an upgrade retry. The durable package component value was updated to `cilium.hubble.peerService.clusterDomain: cozy.local`, then the Relay deployment was restarted after the corrected ConfigMap rendered. This did not alter application routes, tenant workloads, credentials, or storage.

The isolated fixture is deleted after its node maintenance window. Grafana dashboard rendering remains a separate user-interface acceptance test.
