# Evidence model

`verification.json` is a historical verification matrix. It is not a live
cluster-status cache and it is not an activation plan.

Each of the 22 catalog IDs has one or more dated records with the environment,
scope, source documents, checked version or artifact revision when actually
known, and limitations. `checkedVersion` and `checkedRevision` are `null` when
the source did not record them. `evidenceCommit` records the repository commit
that documented a test; it is not an installed artifact revision. A provider
record may instead list exact tested `components`, such as LiteLLM, without
claiming that the provider itself has that version.

When a trusted live observation includes `version` or `revision`, the helper
compares it with the matching checked field and reports `current`,
`version-mismatch`, or `revision-mismatch`. Without a compatible live value,
staleness remains `unknown-until-live-revision-match`; remote provider checks
use `historical-only`.

The manager keeps these three concepts distinct:

1. Desired configuration is the selected profile or native tenant setting.
2. Observed readiness is a read-only probe of declared Kubernetes resources.
3. Historical evidence is the recorded runtime or planning result from this
   matrix.

`cozy_modules.evidence.load_evidence(root)` returns historical entries keyed
by module ID. `evidence_for(root, module_id, observed=None)` returns a
defensive copy for one module and performs only the optional metadata
comparison. Neither function calls Kubernetes or provider APIs.

The UI labels tenant modules as Cozystack-controlled and links to their
upstream procedure. Historical local source paths link to the repository's
HTTPS GitHub view; external links are accepted only over HTTPS. It keeps only
the small existing set of supported native plan actions visible. A card marked
functional in historical evidence is not a claim that its current live version
is ready.
