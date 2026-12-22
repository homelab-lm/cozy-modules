# Evidence model

`verification.json` is a historical verification matrix. It is not a live
cluster-status cache and it is not an activation plan.

Each of the 22 catalog IDs has one or more dated records with the environment,
scope, source documents, checked version or revision when actually known, and
limitations. `checkedVersion` and `checkedRevision` are `null` when the source
did not record them. `staleness` remains
`unknown-until-live-revision-match` unless a future read compares the recorded
revision with the live resource; remote provider checks use `historical-only`.

The manager keeps these three concepts distinct:

1. Desired configuration is the selected profile or native tenant setting.
2. Observed readiness is a read-only probe of declared Kubernetes resources.
3. Historical evidence is the recorded runtime or planning result from this
   matrix.

`cozy_modules.evidence.load_evidence(root)` returns historical entries keyed
by module ID. `evidence_for(root, module_id)` returns a defensive copy for one
module. Neither function calls Kubernetes or provider APIs.

The UI labels tenant modules as Cozystack-controlled and links to their
upstream procedure. It keeps only the small existing set of supported native
plan actions visible. A card marked functional in historical evidence is not a
claim that its current live version is ready.
