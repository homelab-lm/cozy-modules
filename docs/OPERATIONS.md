# Module lifecycle

`python -m cozy_modules validate` checks metadata and dependency references.
`python -m cozy_modules plan` produces a proposal only. It never invokes
Kubernetes, Flux, a cloud GPU provider, or an installer.

`python -m cozy_modules status --snapshot` renders evidence collected by an
approved observer. `status --kubeconfig` reads only module objects declared by
`statusProbe`; it never reads Secrets and never changes a Kubernetes object.

Enabling and disabling are separate reviewed operations. A disable proposal
stops when another enabled module depends on its target. Stateful module
removal requires an explicit retention and backup decision outside this tool.

Native tenant services keep their official Cozystack ownership. Platform
components are enabled through the Platform Package. This repository records
the desired change and its verification, then a separately authorized operator
applies it.
