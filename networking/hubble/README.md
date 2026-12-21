# Hubble

Hubble is Cilium network observability. It provides flow records, DNS visibility, drop reasons, and selected L7 metrics. Cozystack keeps it disabled by default to reduce platform resource use.

## Activation plan

1. Confirm the Monitoring tenant service is healthy and capture Cilium baseline resources.
2. Enable Hubble, Relay, UI, and only the metrics required by dashboards through the existing `cozystack.networking` Package component values.
3. Set `cilium.hubble.peerService.clusterDomain` to the cluster DNS suffix. The Dell lab uses `cozy.local`; the upstream default is `cluster.local`.
4. Use a disposable namespace with an allow and deny policy to generate representative traffic.
5. Verify Relay and UI readiness, Grafana flow dashboards, DNS/drop metrics, and namespace filtering.

## Data handling

Use labels and retention that match the tenant privacy model. Do not enable high-cardinality HTTP labels without first checking the monitoring capacity.

## Rollback

Disable Hubble through the same `cozystack.networking` Package component values after verifying no dashboard or alert rule depends on it. Preserve the baseline and record any retained data window.
