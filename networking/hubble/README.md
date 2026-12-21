# Hubble

Hubble is Cilium network observability. It provides flow records, DNS visibility, drop reasons, and selected L7 metrics. Cozystack keeps it disabled by default to reduce platform resource use.

## Activation plan

1. Confirm the Monitoring tenant service is healthy and capture Cilium baseline resources.
2. Enable Hubble, Relay, UI, and only the metrics required by dashboards through the existing `cozystack.networking` Package component values.
3. Set `cilium.hubble.peerService.clusterDomain` to the cluster DNS suffix. The Dell lab uses `cozy.local`; the upstream default is `cluster.local`.
4. Confirm that `hubble-metrics` is scraped by the monitoring stack. If the native Cilium release has no ServiceMonitor for that Service, apply `service-monitor.yaml`; the VictoriaMetrics operator converts it into a VMServiceScrape. Avoid installing a second monitor when one already selects the same endpoint.
5. Use a disposable namespace with an allow and deny policy to generate representative traffic.
6. Verify Relay and UI readiness, Grafana flow dashboards, DNS/drop metrics, and namespace filtering.

## Data handling

Use labels and retention that match the tenant privacy model. Do not enable high-cardinality HTTP labels without first checking the monitoring capacity.

The lab uses the scoped `cozy-modules-hubble-metrics` ServiceMonitor in `cozy-cilium`. It collects the existing port 9965 without changing the Cilium Package. If removing this integration, delete only that ServiceMonitor and allow the operator to remove its converted VMServiceScrape.

## Rollback

Disable Hubble through the same `cozystack.networking` Package component values after verifying no dashboard or alert rule depends on it. Preserve the baseline and record any retained data window.
