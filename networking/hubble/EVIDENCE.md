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

The first rollout used the upstream peer-service suffix `cluster.local`, which did not match this lab's `cozy.local` DNS suffix. Relay therefore received no peer addresses and Cilium stayed in an upgrade retry. The durable package component value was updated to `cilium.hubble.peerService.clusterDomain: cozy.local`, then the Relay deployment was restarted after the corrected ConfigMap rendered. This did not alter application routes, tenant workloads, credentials, or storage.

The remaining functional check is an isolated allowed/denied traffic fixture and Grafana dashboard query. The flow metric proves collection is live, while the policy fixture remains a separate acceptance test.
