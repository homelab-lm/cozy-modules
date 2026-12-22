# Configuration drift

The read-only recipe comparison renders the selected environment profile and
reads only the exact allowed native resource types and names. It compares
declared desired paths, preserves unrelated fields, and includes the observed
resource version. Package membership is additive. An independently existing
Package remains visible in the missing bundle-membership result, so adding it
to the platform declaration can be reviewed without treating it as uninstalled.

Blocked or disabled recipes do not read the cluster. External, adopted and
hardware-specific procedures are manual. Failed or unavailable reads produce
unknown status and never a proposed destructive change.

The Dell lab read-only baseline on 2026-12-22 found the five enabled native
tenant flags and declared Hubble fields in sync. Velero, Keycloak and KEDA have
explicit bundle-membership differences to review alongside already installed
Packages. NFS and the full OpenTelemetry recipe require environment inputs.
No live configuration was applied during this comparison.
