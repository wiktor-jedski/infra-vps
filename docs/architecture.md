# VPS architecture

**Status: approved design, not yet deployed.** Active means selected for the target system. The [implementation plan](implementation-plan.md) defines the migration order and verification gates. The [decision index](#decision-index) records the 33 choices behind the design.

## System overview

Today, an operator uses SSH to pull Obiad images, build Homepage and Changes, and run Docker Compose. This repository owns the shared Caddy, Prometheus, Grafana and node-exporter stack. Its Compose `default` network is in use: it connects Caddy, Grafana and Prometheus. Do not remove it independently of the stack.

The target is one K3s node on the existing VPS. Each application repository produces private images. A reviewed change to `infra-vps` selects the exact images to deploy. Argo CD reconciles that change without giving CI access to Kubernetes. The system favors reproducible releases over high availability.

```mermaid
flowchart LR
    Data[Private obiad-data] -->|Pinned revision| CI[Application workflows]
    CI -->|Scanned images| Registry[Private GHCR]
    CI -->|GitHub App opens PR| PR[Release digests]
    PR -->|Checks and operator merge| Git[Public infra-vps master]
    subgraph VPS[Single K3s node]
        Argo[Argo CD] -->|Reconciles| Resources[Kubernetes resources]
        Node[Kubelet] -->|Starts| Pods[Application pods]
        Resources -->|Declare| Pods
        Edge[Caddy] -->|ClusterIP Services| Pods
    end
    Git -->|Read only| Argo
    Registry -->|Pull by digest| Node
    Client[Public clients] -->|HTTPS| Edge
```

## ARCH-001 — Host and bootstrap

| Attribute | Value |
| --- | --- |
| Type | Deployment |
| Status | Active |
| Requirements | Architecture overhead: fit the current host and make installation repeatable by one operator. |
| Dependencies | Existing VPS, operator workstation, SSH, K3s, Helm |

**Responsibility:** Establish the cluster and hand control of production workloads to GitOps.

One VPS runs the control plane and workloads. Install a pinned K3s release manually with Traefik disabled, ServiceLB, local-path storage, network policy enforcement and secrets encryption at rest. Bootstrap non-HA Argo CD and Sealed Secrets from pinned Helm charts. Back up the sealing keys, prepare initial credentials and apply the root Argo CD Application. Record bootstrap configuration in Git without host secrets. Do not give Helm and Argo CD competing ownership of the same resources.

Use single replicas by default. Measure allocatable resources and peak use before setting requests and memory limits. Reserve room for the OS, control plane, image extraction, setup Jobs and overlapping rollout pods. Limit log growth, reclaim unused images and bound metrics storage. Avoid arbitrary CPU limits. Historical sizing notes are not measurements of the current host.

A node loss takes down every workload. Pod restarts can recover processes, not the host or its disk. The disposable k3d cluster exercises the same manifests with isolated credentials, local ports and non-production data. Docker Compose remains the everyday application development environment.

## ARCH-002 — Application builds

| Attribute | Value |
| --- | --- |
| Type | Module |
| Status | Active |
| Requirements | Architecture overhead: produce traceable, private artifacts without exposing production inputs to experimental code. |
| Dependencies | GitHub Actions, GitHub Container Registry (GHCR), Trivy, application repositories |

**Responsibility:** Turn one selected source revision into a complete, scanned release or report failure.

**Contract:** A release contains the source revision, build mode, test outcome or explicit bypass, and the digest of each required image. Obiad also records its pinned data revision. All six packages under `ghcr.io/wiktor-jedski/` are private: `homepage`, `obiad-frontend`, `obiad-backend`, `obiad-setup`, `changes-frontend` and `changes-backend`.

| Trigger | Application tests | Obiad input | Output |
| --- | --- | --- | --- |
| Pull request | Required | Synthetic | Checks only |
| Push to `master` | Must pass before the release build | Pinned private data | Publish and propose promotion |
| Manual build of `master` | Bypassed | Pinned private data | Publish and mark the PR as tests bypassed |
| Manual build of any other branch or commit | Bypassed | Synthetic | Build and scan only; no promotion or production credentials |

Only a trusted `master` release may publish or promote. A manually supplied revision must not inherit privileges merely because the workflow definition came from `master`. Keep sensitive steps and credentials out of untrusted builds. Use a protected, read-only deploy key for the private submodule. Do not expose private data through logs, public caches or workflow artifacts.

Scan each final image before publication. Fail on detected secrets and fixable HIGH or CRITICAL vulnerabilities. Report unfixed findings. Exceptions need a reason and expiry. A manual build skips tests, not security checks. Publish the scanned artifacts directly to GHCR with the workflow's package token. Keep registry billing distinct from Actions artifact storage; [GitHub currently exempts container storage and bandwidth](https://docs.github.com/en/billing/concepts/product-billing/github-packages).

## ARCH-003 — Promotion into Git

| Attribute | Value |
| --- | --- |
| Type | Interface |
| Status | Active |
| Requirements | Architecture overhead: keep production approval separate from publication and group related image versions. |
| Dependencies | ARCH-002, GitHub App, protected `infra-vps` branch |

**Responsibility:** Propose exactly one application's release for operator review.

**Contract:** After every required image has been scanned and published, the trusted workflow obtains a short-lived GitHub App installation token. The App is installed only on `infra-vps` with contents and pull requests read/write and metadata read. It opens a PR changing the application's Kustomize image digests. It cannot bypass branch protection. Never put its private key in Git or a workflow for an untrusted ref.

The PR identifies the source revision, test status, release group and digests. Include the Obiad data revision for traceability, not as a second approval variable. No PR for a partial release, failed scan or non-`master` build. An unchanged digest may remain the same. Check the complete proposed set against that build's release information, not just the changed lines. Review stale proposals before merging; a delayed build must not silently supersede a newer release.

The operator merges after required checks pass. No second human reviewer is required. The public repository exposes deployment metadata and encrypted secrets, not private source, credentials, recordings or registry contents. A single merge groups desired versions; it does not make Kubernetes updates or database mutations atomic.

## ARCH-004 — Desired state and reconciliation

| Attribute | Value |
| --- | --- |
| Type | Mechanism |
| Status | Active |
| Requirements | Architecture overhead: reproduce the approved state without manual deployment commands. |
| Dependencies | ARCH-001, ARCH-003, Argo CD, Kustomize, Helm |

**Responsibility:** Reconcile the single production environment from the protected `master` branch of `infra-vps`.

The root Application selects the platform and application definitions. Kustomize renders first-party workloads. Use pinned upstream Helm charts where appropriate. Keep local rehearsal overrides out of the production selection. Argo CD reads public Git; it needs neither Git write access nor an image updater.

Enable automated sync, self-healing and pruning, with `allowEmpty: false` and bounded retries. Require explicit operator control over pruning or deleting namespaces, PVCs and other irreplaceable state. Empty-render protection alone does not protect a single deleted PVC. Check StatefulSet retention, volume reclaim behavior and cascading Application deletion separately.

A failed sync must remain visible. Inspect health and events before retrying or reverting. An Argo CD outage pauses reconciliation, not the running workloads. Document how to pause the controlling reconciliation path for maintenance, reconcile the intended change in Git and resume. Reverting Git restores image references only while the digests remain available; it does not reverse database changes.

## ARCH-005 — Credentials and administration

| Attribute | Value |
| --- | --- |
| Type | Mechanism |
| Status | Active |
| Requirements | Architecture overhead: keep administrative access and plaintext credentials out of public Git and application CI. |
| Dependencies | ARCH-001, Sealed Secrets, GHCR, SSH |

**Responsibility:** Deliver each credential only to its intended consumer.

Seal workstation-generated Secrets for the intended name, namespace and cluster. Commit only encrypted SealedSecrets. The controller creates runtime Secrets for database roles, provider keys, Grafana and namespace-local `imagePullSecrets`. Use read-only package credentials for cluster pulls, never publishing credentials. Keep the GitHub App key and submodule key in protected CI settings, not workload Secrets.

Store sealing private keys securely off the VPS, refresh the backup after renewal and test recovery. Restore those keys before reconciling existing ciphertext on a rebuilt cluster. Use separate keys for k3d. Encryption at rest does not replace access controls or key backup.

Use a dedicated local kubeconfig context over an SSH tunnel. Preserve Kubernetes API certificate verification. Bind dashboard port forwards to loopback. Keep the API, Argo CD, Prometheus and Grafana off the public internet. Only SSH and the public web listeners need external access.

## ARCH-006 — Public HTTP routing

| Attribute | Value |
| --- | --- |
| Type | Interface |
| Status | Active |
| Requirements | Architecture overhead: preserve public URLs and TLS while isolating Kubernetes administration. |
| Dependencies | ARCH-001, ARCH-007, DNS, ACME |

**Responsibility:** Terminate TLS and route requests through Caddy in `edge`.

**Contract:** One Caddy Deployment uses `Recreate`, a ConfigMap for its Caddyfile, a PVC for ACME state and a LoadBalancer Service via ServiceLB. Expose HTTP and HTTPS on TCP 80/443 and preserve HTTP/3 on UDP 443. Reissue certificates on migration. Resolve upstreams through namespace-qualified Kubernetes Service DNS, not pod IPs or Docker aliases.

| Public host | Allowed routes | Do not expose |
| --- | --- | --- |
| `jedski.pl` | Homepage on port 3000 | `/metrics`, `/grafana` and its subtree |
| `obiad.jedski.pl` | `/api/*` to backend on 8080; other public requests to frontend on 8080 | `/metrics*`, `/health` |
| `changes.jedski.pl` | Frontend on 80, which proxies its backend | `/metrics*`, `/healthz` |

Preserve permanent `www` redirects to the matching canonical host, including path and query. Apply denials before catch-all routes. Retire the public Grafana route and its Caddy basic-auth credentials. Private Grafana must work without the old public subpath.

## ARCH-007 — Network isolation

| Attribute | Value |
| --- | --- |
| Type | Mechanism |
| Status | Active |
| Requirements | Architecture overhead: replace isolated Compose networks with explicit pod traffic rules. |
| Dependencies | ARCH-001, Kubernetes NetworkPolicy, cluster DNS |

**Responsibility:** Limit application traffic to known callers and destinations.

Use `argocd`, `sealed-secrets`, `edge`, `observability`, `homepage`, `obiad` and `changes` namespaces. Default-deny both ingress and egress in the three application namespaces. A namespace alone provides no traffic isolation. Allow both ends of a connection when both are restricted.

| Caller | Permitted destination |
| --- | --- |
| Caddy | Only the upstreams in ARCH-006 |
| Prometheus | Homepage, Obiad backend and Changes backend metrics ports; node-exporter |
| Changes frontend | Changes backend on TCP 8080 |
| Each backend; Obiad setup Job | Its own PostgreSQL on TCP 5432 |
| Pods requiring name resolution | Cluster DNS on UDP and TCP 53 |
| Changes backend | External HTTPS on TCP 443 for OpenAI and Gemini |

Exclude cluster and private destinations from the external HTTPS allowance. Standard NetworkPolicy cannot restrict by DNS name or HTTP path. A metrics port shared with an application endpoint grants network access to that port, not just `/metrics`. Keep HTTP restrictions in the routing layer.

## ARCH-008 — Persistent state and recovery

| Attribute | Value |
| --- | --- |
| Type | Data |
| Status | Active |
| Requirements | Architecture overhead: preserve non-reproducible state through a planned in-place migration. |
| Dependencies | ARCH-001, ARCH-005, K3s local-path storage |

**Responsibility:** Define which state to transfer, regenerate or discard.

Each application that needs PostgreSQL owns a separate single-replica StatefulSet and PVC. Use local-path storage and PVCs, not application-specific VPS paths. Disk persistence survives pod replacement, not node loss.

| Owner | Contract and migration flow |
| --- | --- |
| Changes | Stop writers. Save a consistent PostgreSQL dump and the entire audio tree, including `.identity`, to the operator's machine. Restore them together before starting the backend. The database volume ID and file must match. |
| Obiad | Rebuild PostgreSQL from the pinned release only after verifying no unique state would be lost. Keep the original volume until acceptance. |
| Caddy | Reissue certificates and persist new ACME state. Preserve the old volumes for rollback. |
| Observability | Recreate dashboards and datasource from Git. Recreate Grafana users and settings. Discard old metrics and start a fresh Prometheus PVC. |
| Operator | Preserve required credentials securely and back up sealing keys separately from Git. |

No recurring off-site backup or recovery-time guarantee is included. The one-time migration copy does not cover subsequent writes. Losing the VPS can lose new recordings and database changes.

## ARCH-009 — Release execution

| Attribute | Value |
| --- | --- |
| Type | Collaboration |
| Status | Active |
| Requirements | Architecture overhead: respect application startup order, single-writer rules and schema compatibility. |
| Dependencies | ARCH-004, ARCH-005, ARCH-007, ARCH-008 |

**Responsibility:** Coordinate Argo CD, Kubernetes controllers, setup Jobs and application pods during updates.

- **Homepage:** Ship posts, CV and static files inside the image. Use rolling updates and readiness checks. No production content mount.
- **Obiad:** An operator advances the `obiad-data` submodule pin in `obiad`. Require a clean, matching data checkout. Preserve release metadata, catalog checks, minimum meal count, recipe and photo checksums. Remove `OBIAD_ACCEPTED_DATA_COMMIT`; review of content and publication rights moves to the pin change and release PR. Keep photos embedded in cacheable layers and compile animations with the frontend. Private images do not hide assets delivered to browsers.
- **Obiad startup:** Run release preflight before database mutation. Wait for PostgreSQL readiness, then run an ordered setup Job that validates the release, provisions roles, migrates, loads the catalog and grants runtime access. Gate the new backend on Job success and the frontend on backend readiness. Use rolling updates only for compatible changes. For incompatible changes, stop affected traffic and old writers before mutation. A failed Job blocks rollout; it does not undo completed migrations.
- **Changes:** Start the backend only after storage restoration and PostgreSQL readiness. Run one backend replica with `Recreate`. Its exclusive file lock and startup recovery require one writer. Verify the database/audio pair before serving. Roll the frontend separately. Brief interruptions are acceptable.

## ARCH-010 — Observability

| Attribute | Value |
| --- | --- |
| Type | Module |
| Status | Active |
| Requirements | Architecture overhead: maintain existing operational visibility within the host budget. |
| Dependencies | ARCH-005, ARCH-007, ARCH-008, Prometheus, Grafana, node-exporter |

**Responsibility:** Preserve the existing metrics and dashboards without introducing an operator.

**Contract:** In `observability`, run standalone Prometheus with Kubernetes discovery, a node-exporter DaemonSet and Grafana with provisioned dashboards and datasource. Preserve the `homepage-web`, `obiad`, `changes` and `node-exporter` jobs and dashboard label semantics. Verify actual queries, not just target health. Keep the 15-second scrape interval and 15-day retention target, with a measured disk cap that can shorten retention. Access Grafana through port forwarding only.

## ARCH-011 — Infrastructure validation

| Attribute | Value |
| --- | --- |
| Type | Mechanism |
| Status | Active |
| Requirements | Architecture overhead: detect unsafe desired-state changes before a merge reaches the single node. |
| Dependencies | ARCH-003, ARCH-004, GitHub Actions, local k3d |

**Responsibility:** Verify the Git interface separately from runtime behavior.

Require static PR checks: yamllint, Kustomize and Helm rendering, Kubeconform with matching Kubernetes and custom-resource schemas, Trivy configuration scanning, Gitleaks and release consistency checks. Validate rendered output, including immutable application references. Public PR workflows must not receive production credentials or run untrusted code with write privileges. Static checks do not prove image availability, networking or storage recovery. Rehearse those in k3d and verify host-specific behavior during cutover.

## Decision index

The numbered decisions trace the approved design to its implementation surfaces. They are not completion claims.

| Decision | Choice and reason | Coverage |
| --- | --- | --- |
| 01 | K3s for a single host | ARCH-001 |
| 02 | In-place cutover with planned downtime, not dual operation | ARCH-008, plan phase 7 |
| 03 | Preserve unique state; regenerate reproducible state | ARCH-008 |
| 04 | Separate PostgreSQL StatefulSets and local-path PVCs | ARCH-008 |
| 05 | One local migration copy; defer paid recurring backups | ARCH-008 |
| 06 | Keep Caddy in-cluster; disable Traefik | ARCH-001, ARCH-006 |
| 07 | One GitOps repository for platform and applications | ARCH-004 |
| 08 | Operator merges automated digest PRs | ARCH-003 |
| 09 | Manual builds on any revision; only trusted `master` promotes | ARCH-002 |
| 10 | GHCR; keep Obiad assets embedded and optimize layers | ARCH-002, ARCH-009 |
| 11 | All six application packages private | ARCH-002 |
| 12 | Sealed Secrets and K3s encryption at rest | ARCH-005 |
| 13 | Public `infra-vps` after history audit | ARCH-003, plan phase 1 |
| 14 | Application CI coordinates releases; Argo CD deploys | ARCH-003, ARCH-004 |
| 15 | Remove duplicate data acceptance variable, not integrity checks | ARCH-009 |
| 16 | Dedicated GitHub App for cross-repository PRs | ARCH-003 |
| 17 | Balanced Trivy gate, including manual builds | ARCH-002 |
| 18 | Kustomize for workloads, Helm for upstream charts | ARCH-004 |
| 19 | Explicit ingress and egress permissions | ARCH-007 |
| 20 | SSH tunnel and private dashboards | ARCH-005 |
| 21 | Auto-sync, self-heal and prune with deletion safeguards | ARCH-004 |
| 22 | Workload-specific updates; brief interruptions acceptable | ARCH-009 |
| 23 | Disposable k3d rehearsal before downtime | ARCH-001, ARCH-011 |
| 24 | Compose locally, Kubernetes only in production | ARCH-001 |
| 25 | Trusted `master` builds alone may read private Obiad data | ARCH-002 |
| 26 | Manual submodule pin, independent data validation | ARCH-009, plan phase 2 |
| 27 | Immutable homepage content | ARCH-009 |
| 28 | Migrate the current monitoring stack first | ARCH-010 |
| 29 | Static infrastructure CI and local runtime tests | ARCH-011 |
| 30 | Existing VPS and cost envelope | ARCH-001 |
| 31 | Non-HA; no false redundancy on one host | ARCH-001 |
| 32 | Manual bootstrap, declarative workload management | ARCH-001, ARCH-004 |
| 33 | Nine gated phases; defer optional work | [Implementation plan](implementation-plan.md) |
