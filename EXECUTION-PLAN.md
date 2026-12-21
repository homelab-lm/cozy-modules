# Cozy Modules — execution plan

Status: approved for autonomous execution on December 21, 2026. The Dell lab is available for controlled module installation and tests. Vast.ai and RunPod each have a USD 20 total test budget; physical hardware experiments are deferred until suitable equipment is connected.

## Goal

Build `homelab-lm/cozy-modules`, a versioned infrastructure repository for Cozystack 1.8.0, with a declarative module inventory, dependency-aware enablement, observable health, and repeatable deployment and rollback. Reuse official packages and integrations where they exist. Provide a single OCI entry point and an administrator-facing module manager; keep the private application marketplace separate. Support external GPU provisioning and locally managed GPU capacity through explicit provider adapters.

Completion means each component has a documented installation/configuration path, reproducible tests, evidence, and an accurate status. Hardware- or provider-dependent tests remain visibly pending until real prerequisites and execution authorization exist. CPU, mock, catalog, and GPU tests are tracked separately.

## Starting point

Read-only snapshot from the `admin@cozy-vlab-dell` context, December 21, 2026:

- Cozystack 1.8.0, Kubernetes 1.36.5, Talos 1.14.4, 11 VMs on Dell R630/R640 Proxmox hosts; 11/11 nodes Ready, 134/134 HelmReleases Ready, 21/21 PVCs Bound, zero advertised GPU resources.
- Root Ingress and Monitoring are active. Etcd, SeaweedFS, Gateway, ComputePlane and central tracing are disabled in the root tenant. Existing tenant applications and private OCI marketplace remain in use.
- Knative Serving 1.24.2 and KServe 0.21.0 controllers are already running. Adopt their actual manifests and ownership before changing a release.
- Velero is running; no BackupStorageLocation was found in the previous audit. A successful restore still requires a test.
- GitHub organization `homelab-lm` is reachable; `homelab-lm/cozy-modules` did not exist at the time of the check. Create it during execution, with private visibility initially unless Miguel requests otherwise.

## Proposed repository

```text
cozy-modules/
  core/                # ingress, monitoring, etcd, computeplane
  storage/             # seaweedfs, nfs-csi, velero
  networking/          # gateway, hubble
  security/            # keycloak
  observability/       # opentelemetry
  serverless/          # keda, knative, kserve
  hardware/            # bootbox
  gpu/                 # nvidia-gpu-operator, hami
    providers/         # vast-ai, runpod, ubuntu, proxmox, cozystack-baremetal
  profiles/            # laboratory, production
  packages/            # PackageSource and small integration charts, where needed
  schemas/             # module configuration contract
  tests/               # shared fixtures and integration scenarios
  docs/                # module guides, architecture and operations
  .github/             # CI and issue/PR templates
```

Keep module-specific manifests, values, metadata and tests in their owned directories. Place shared contracts in one location. Start with declarative configuration and a thin plan/apply interface using existing Kubernetes, Flux and Cozystack resources. Add a controller only where an asynchronous lifecycle or persistent reconciliation genuinely requires it. Proposed module UI uses read-only inventory first, then authenticated operations backed by the same contract. A package tap registers sources; module activation is a separate operation. Do not copy official charts solely to repackage them.

## Module inventory and acceptance

| Module | Control path | Minimum functional verification |
|---|---|---|
| Ingress | Existing tenant module | Existing dashboard and app route respond with expected TLS/HTTP; record baseline |
| Monitoring | Existing tenant module | Query a real pod metric; read a log and verify tenant access scope |
| Etcd | Tenant flag, shared service only | Health/member status, write/read disposable key, verify dedicated tenant-Kubernetes etcd remains independent |
| ComputePlane | Tenant flag | Disposable compute plane, usable worker, isolated test workload, clean teardown; automatic catalog placement is not available in 1.8 |
| SeaweedFS | Tenant flag and official package | Bucket class, isolated bucket, authenticated put/get/delete, replication and capacity evidence |
| NFS CSI | `cozystack.nfs-driver` optional package | NFS export exists, dynamic RWX PVC, two pods read/write same data, reclaim policy check |
| Velero | Existing official package and backup location configuration | Backup isolated namespace/PVC, restore into new namespace, compare payload; no production restore |
| Gateway | Platform and per-tenant Gateway API settings | Dedicated test tenant IP/route/TLS, reachability and isolation; existing ingress paths verified before migration |
| Hubble | Native Cilium configuration | Relay/UI and flow metrics; demonstrate traffic allowed/denied in isolated test; dashboard/Grafana check |
| Keycloak | Official OIDC/platform configuration | HTTPS issuer, login as test user, admin/view roles, tenant access denied where appropriate; preserve emergency admin path until verified |
| OpenTelemetry | Monitoring trace collector/backend settings and app SDK | Trace a request through test API and downstream service, observe spans in Grafana, tenant scope and sampling |
| KEDA | `cozystack.keda` optional package | Disposable RabbitMQ or compatible queue workload scales up/down, consumes queue; verify metrics |
| Knative | Adopt current upstream controller/CRDs/ingress integration | HTTP echo, requests at scale, scale to zero and cold start, route access |
| KServe | Adopt current upstream controller/runtime and modes | CPU model predictor with reproducible input/output; separate real GPU model scenario |
| BootBox | `cozystack.bootbox` and machine configuration | Render exact MAC/IP/UEFI boot configuration; test on isolated approved physical node, avoid competing DHCP |
| NVIDIA GPU Operator | Native package variant per management cluster | Correct device mode and allocatable resources, GPU inventory, CUDA test or VM passthrough according to mode |
| HAMi | Native Kubernetes tenant addon with compatible GPU Operator | Fractional requests from two GPU pods, GPU memory/compute limits, workload isolation; real GPU required |

## Shared contract and module controls

Each module declares identity, scope (platform, tenant, tenant Kubernetes or external), upstream owner/source and pinned version, prerequisites, configuration schema, permission requirements, desired state and verified health. Profile choices are explicit and versioned; credentials are referenced, never committed or returned to the UI. Commands/UI should expose a preview including changes, dependencies, risk and affected workloads, then execute the authorized change and show evidence. Runtime health and desired state are separate. Include available, enabled, healthy, degraded, disabled, and test-pending states as applicable. Exercise the lifecycle against fixtures and test repeated reconciliation after an interruption.

Native tenant flags and platform package values remain the source of truth. A platform `disabledPackages` entry excludes a component from reconciliation but does not remove an already-installed Package. Disable/removal must analyze dependent resources, persistence, CRDs and data; stateful services require a data-retention/backup decision before removal. Do not treat an enabled toggle as permission to destroy data. For the native Modules view, only real tenant HelmReleases with the platform's module contract are shown. Platform-wide and external integrations need an accurate administrator inventory, not placeholder cards.

## GPU provider plan

| Provider | Priority | Design | Acceptance |
|---|---|---|---|
| Vast.ai | First | Offers search, instance create/start/status/stop/delete, templates, secure endpoint, rate/budget/time ceilings | Read-only offer/price lookup; mocked lifecycle including retries; authorized short rental runs real inference, is terminated and reconciles charges |
| RunPod | First | Pod lifecycle and Serverless endpoints as separate operations; API credentials and network volume lifecycle | Mock and read-only inventory; authorized short Pod or endpoint test, real inference, teardown and billing check |
| Cozystack bare metal | First | Dedicated GPU hosts; choose cluster-wide GPU Operator variant before activation; passthrough to tenant workers for HAMi | Verify IOMMU/PCI identities; CUDA or tenant workload, exclusive/fractional allocation tests, DCGM metrics, recovery |
| Ubuntu | Later | Host driver/toolkit plus Kubernetes GPU workload path or a remote inference agent, depending on chosen topology | `nvidia-smi`, container CUDA and authenticated endpoint; cluster node membership only after compatibility validation |
| Proxmox | Later | VM PCI passthrough or CT device access with compatible host drivers; expose verified worker/inference endpoint | VM/CT GPU visibility, CUDA model inference, isolation and restart behavior |

Vast and RunPod are external compute resources with their own lifecycle and billing. Cloud GPU instances are typically containerized, so model serving via authenticated endpoints is the initial integration; joining them as Kubernetes nodes requires independent host, network and privilege verification. Keep control plane and synchronous storage local. Provisioned endpoints may integrate with LiteLLM, vLLM, KServe or Hermes once service-specific compatibility is tested. Cozystack 1.8's management GPU Operator variants (`default`, `vgpu`, `container`) are mutually exclusive at the cluster level. HAMi is documented for tenant Kubernetes workloads, not a direct overlay on management `container` mode. NVIDIA vGPU requires hardware and driver/license compatibility. Never report a mock/CPU result as GPU inference evidence.

The common provider contract covers GPU model/count, runtime image, region, hourly and total cost ceilings, TTL, persistent storage, network exposure and endpoint mode. Reconcile creation, health, termination and any continuing billable resources using provider IDs. An idempotent request must not create a second rental after a timeout. Record audit events, provide a termination switch and verify that credentials are accessed only by authorized administrators. Reuse official provider APIs and existing account tooling where suitable.

## Small execution tasks and release gates

All implementation tickets start from an approved scope; each is an English GitHub issue, feature branch, focused test and independently reviewed PR. Tasks below are issue candidates with stable work IDs, not existing GitHub issue numbers.

| ID | Task | Owner | Dependencies | Exit check |
|---|---|---|---|---|
| 00.1 | Create repository; README, license choice, protection and CI | Coordinator | Plan approval | GitHub repo and first CI PR verified |
| 00.2 | Freeze authoritative live baseline and inventory ownership | Reviewer | 00.1 | Safe baseline artifact and existing owner map |
| 01.1 | Define module schema, profiles and validation | Foundation | 00.1 | Schema rejects invalid config; all 17 entries covered |
| 01.2 | Implement plan/diff and dependency graph | Foundation | 01.1 | Deterministic ordering, cycle and absent dependency tests |
| 01.3 | Implement native adapters and idempotent reconciliation | Foundation | 01.2 | No-change repeat, failure/retry tests; unknown resources retained |
| 01.4 | Build OCI sources, pinned versions and release workflow | Foundation | 01.1 | Offline `cozypkg validate`, artifact pull/digest evidence |
| 02.1 | Wrap existing Ingress and Monitoring | Core | 01.1 | Read-only health and functional baseline |
| 02.2 | Etcd shared tenant service | Core | 02.1,01.3 | Isolated write/read; no prod changes |
| 02.3 | ComputePlane | Core | 02.1,01.3 | Isolated worker smoke and cleanup |
| 03.1 | SeaweedFS configuration and bucket test | Storage | 01.1,01.3 | Real S3 CRUD and quota/capacity evidence |
| 03.2 | NFS CSI integration | Storage | 01.1,01.3 | Shared RWX round trip against authorized export |
| 03.3 | Velero existing installation adoption and backup/restore | Storage | 03.1 | Actual restore with checksum |
| 04.1 | Gateway API and isolated route | Network/Security | 02.1,01.3 | HTTPS route plus baseline existing ingress |
| 04.2 | Hubble observability | Network/Security | 02.1,01.3 | Real flow and metrics |
| 04.3 | Keycloak role and identity configuration | Network/Security | 02.1,01.3 | Login/role isolation with rollback route |
| 04.4 | OpenTelemetry tracing | Network/Security | 02.1,01.3 | Real multi-service trace |
| 05.1 | KEDA queue autoscaling | Serverless | 01.3 | Scaling and queue processing |
| 05.2 | Adopt Knative Serving 1.24.2 and existing Kourier integration | Serverless | 00.2,01.3 | Serving/scale-to-zero test, pinned ownership |
| 05.3 | Adopt KServe 0.21.0 and serving runtimes | Serverless | 05.2 | Real CPU inference, no duplicate controller |
| 06.1 | BootBox machine enrollment and render | Core | 01.1 | MAC/UEFI config checked offline |
| 06.2 | BootBox isolated physical PXE trial | Core | 06.1, test host | Targeted boot and network isolation evidence |
| 07.1 | GPU provider schema, credentials references and cost policy | GPU | 01.1 | Budget/TTL/lifecycle mock tests |
| 07.2 | Vast.ai adapter | GPU | 07.1 | Mock and read-only discovery lifecycle verified |
| 07.3 | RunPod adapter | GPU | 07.1 | Mock and read-only discovery lifecycle verified |
| 07.2a | Vast.ai paid GPU smoke | GPU | 07.2, budget/credentials | Real inference, verified termination and billable resource inventory |
| 07.3a | RunPod paid GPU smoke | GPU | 07.3, budget/credentials | Real inference, verified termination and billable resource inventory |
| 07.4 | Cozystack GPU Operator mode and host resource validation | GPU | 07.1,01.3 | Mode choice; test with actual eligible GPU node |
| 07.5 | HAMi tenant integration | GPU | 07.4 | Two workloads; real sharing limits |
| 07.6 | Ubuntu GPU integration design and smoke | GPU | 07.1 | Real CUDA and endpoint when host exists |
| 07.7 | Proxmox VM/CT GPU integration design and smoke | GPU | 07.1 | Real CUDA and endpoint when host exists |
| 08.1 | Admin inventory and status view | Foundation | 01.1,01.2 | 17 module entries and 5 provider paths with real evidence |
| 08.2 | Admin activation/deactivation controls and identity enforcement | Foundation | 08.1,01.3,04.3 | Preview, RBAC, idempotency and dependency rejection tests |
| 08.3 | Integration docs, release rollback and profile validation | Coordinator | 01.4,02–07 software deliverables,08.2 | Reproducible lab profile and explicit pending hardware gates |
| 09.1 | Independent system acceptance and candidate release | Reviewer | 08.3 | CI + regression baseline, no unexpected changes, evidence matrix |

## Execution by agents

Coordinator owns the main branch, cross-cutting contracts, live changes, deployment windows, issue/PR acceptance and evidence consolidation. After schema agreement, work in parallel in independent branches/worktrees:

- Foundation agent: `schemas/`, `profiles/`, `packages/`, shared validation, manager UI and CI after initial scaffold.
- Core agent: `core/`, `hardware/`.
- Storage agent: `storage/`.
- Network/security/observability agent: `networking/`, `security/`, `observability/`.
- Serverless agent: `serverless/`.
- GPU agent: `gpu/`, creating separate provider subtasks for Vast and RunPod when capacity permits.
- Independent reviewer: read-only review on rotation, outside the original author's work. Keep coordinator plus at most six concurrent workers within available session capacity; reduce concurrent runtime tests based on measured cluster resources. The existing infrastructure host operation limit applies to physical changes.

Parallelize read-only research, schema-compatible module implementation, tests and PR review. Serialize shared cluster mutations, cluster-wide network/auth/GPU settings, package publication, and hardware changes. Each test agent gets a separate named test tenant or namespace and exact resource ownership. A shared platform operation has one writer and a recorded previous state.

## GitHub and code quality

All repository artifacts, issue titles/bodies, branch names, PRs, commit messages, code identifiers and comments in English. One small feature per PR with an issue link, exact changed behavior, upstream versions, verification and rollback notes. Use short descriptive commits (e.g. `feat(storage): add SeaweedFS profile`). Protect `main` through checks and independent review when supported by the repository settings. No unrelated formatting changes or checked-in credentials/generated workload dumps. Reuse existing charts, APIs and schemas; favor readable small modules, minimal dependencies, plain data and precise error handling. Add focused tests for new behavior, not excessive scaffolding. Review the exact commit tested before merge. The coordinator owns the final approval and publication sequence.

Minimum CI checks: metadata/schema and dependency graph; YAML/Helm lint and render with positive and negative cases; `cozypkg validate` where applicable; mocked provider API/error/timeout/idempotency tests; unit tests for lifecycle and UI authorization; manifests and dependency version checks; secret scanning; build and smoke tests for actual executable code. Run runtime tests only in designated lab using secret references and evidence with timestamps. Publish immutable version tags and record digests; use a versioned OCI index and adopt signatures/verification when supported. Promote from candidate to stable after CI/review and the applicable runtime acceptance. Document exact procedures and test outputs in concise per-module English guides.

## Milestones and parallel schedule

1. Foundation (00–01): establish repo, contract, checks and baseline. Researchers can draft module recipes in parallel while contract is finalized.
2. Native core and infrastructure (02–04, 06): four independent code branches; apply root-level changes in sequence after disposable checks. Backup/restore, networking and identity have dedicated gates.
3. Serverless and providers (05, 07): concurrent CPU serverless tests and provider mock work; actual Vast and RunPod rentals are small, explicitly cost-bounded experiments. Run GPU hardware tests when cards are visible and worker mode is selected. Optional hardware paths stay tracked without blocking unrelated work.
4. Admin and release (08–09): manager inventory, toggle operations, release candidate, independent acceptance and handoff. Publish a clear tested/pending matrix and maintain rollback instructions.

## References

- [Cozystack 1.8 platform package](https://cozystack.io/docs/v1.8/operations/configuration/platform-package/)
- [Component lifecycle](https://cozystack.io/docs/v1.8/operations/configuration/components/)
- [Tenant reference](https://cozystack.io/docs/v1.8/applications/tenant/)
- [Marketplace and PackageSource](https://cozystack.io/docs/v1.8/marketplace/)
- [GPU architecture](https://cozystack.io/docs/v1.8/guides/gpu/)
- [Multi-location clusters](https://cozystack.io/docs/v1.8/operations/multi-location/)
- [Vast API](https://vast.ai/developers/api)
- [RunPod Pods](https://docs.runpod.io/pods/manage-pods)
- [RunPod Serverless](https://docs.runpod.io/serverless/overview)

For paid GPU tests, enforce the approved provider-specific limits before starting instances and ensure actual termination is reconciled. Physical hardware tests depend on available GPU hosts and are deferred. No secrets are included in this plan.
