# VPS architecture

Approved design. Compose still runs production. See the [migration plan][plan].

[plan]: implementation-plan.md

## System overview

Over SSH, the operator pulls Obiad and builds Homepage and Changes.

Compose `default` connects Caddy, Grafana and Prometheus. Keep it until cutover.

The target runs on one VPS. A node failure stops all workloads.

```mermaid
flowchart LR
    Data[Private obiad-data] -->|Pinned revision| CI[Application CI]
    CI -->|Scanned images| GHCR[Private GHCR]
    CI -->|GitHub App| PR[Digest PR]
    PR -->|Checks and operator merge| Git[Public infra-vps master]
    subgraph VPS[One K3s node]
        Argo[Argo CD] -->|Reconciles| Resources[Workloads]
        Resources -->|Declare| Pods
        Kubelet -->|Starts| Pods
        Caddy -->|ClusterIP Services| Pods
    end
    Git -->|Read only| Argo
    GHCR -->|Pull by digest| Kubelet
    Clients -->|HTTPS| Caddy
```

All entries are active design choices. Each states its purpose and dependencies.

## ARCH-001 — Host and bootstrap

Deployment: fit the control plane and workloads on the existing VPS.

Requires the operator workstation, SSH, K3s and Helm.

- Install pinned K3s manually. Disable Traefik. Enable ServiceLB and local-path.
- Enforce network policies and encrypt Secrets at rest.
- Pin Helm charts for non-HA Argo CD and Sealed Secrets.
- Back up sealing keys. Prepare credentials. Apply the root Application.
- Commit bootstrap settings without secrets. Give each resource one owner.

Default to one replica. Measure allocatable capacity and peak demand first.

- Set requests and memory limits from measurements. Avoid arbitrary CPU caps.
- Reserve space for the OS, K3s, image extraction, Jobs and rollout overlap.
- Cap logs and metrics. Reclaim unused images.

Use Compose for development and isolated k3d for migration rehearsals.

## ARCH-002 — Application builds

Module: publish a complete private release from one trusted revision.

Requires application repositories, GitHub Actions, Trivy and GHCR.

| Trigger | Tests | Obiad data | Result |
| --- | --- | --- | --- |
| PR | Required | Synthetic | Checks only |
| Push to `master` | Pass before build | Pinned | Publish and propose |
| Manual `master` | Skip | Pinned | Publish and flag bypass in PR |
| Other manual ref | Skip | Synthetic | Build and scan only |

Trust the selected source ref, not the branch that defines the workflow.

Only trusted `master` releases get production credentials and private data.

- Fetch the pinned submodule with a protected read-only deploy key.
- Keep private data out of logs, public caches and artifacts.
- Record source, mode, test result or bypass, digests and Obiad data revision.
- Scan every final image, including manual builds, before publication.
- Block secrets and fixable HIGH or CRITICAL findings. Report unfixed ones.
- Require a reason and expiry for exceptions.
- Push scanned images directly to GHCR with the workflow package token.

Private packages under `ghcr.io/wiktor-jedski/`:

| App | Complete release |
| --- | --- |
| Homepage | `homepage` |
| Obiad | `obiad-frontend`, `obiad-backend`, `obiad-setup` |
| Changes | `changes-frontend`, `changes-backend` |

Budget Actions artifacts separately from GHCR storage and bandwidth.

## ARCH-003 — Promotion into Git

Interface: separate image publication from production approval.

Requires ARCH-002, a GitHub App and protected `infra-vps` branches.

- Install the App only on `infra-vps`. Grant read access to metadata.
- Grant read/write access to contents and PRs. Allow no protection bypass.
- Keep the private key in protected CI, outside Git and untrusted runs.
- After all images pass and publish, issue a short-lived installation token.
- Open one Kustomize digest PR per app. Include the ARCH-002 release record.
- Use the Obiad data revision for traceability, not a second approval.
- Compare the full set with its build, including unchanged digests.
- Check for newer releases before merging a delayed proposal.

The operator merges after checks pass. No second reviewer is required.

Public Git holds deployment metadata and ciphertext, not private app data.

One merge selects a release. Rollout and database changes are not atomic.

## ARCH-004 — Desired state and reconciliation

Mechanism: reproduce production from protected `infra-vps` `master`.

Requires ARCH-001, ARCH-003, Argo CD, Kustomize and Helm.

- Give Argo CD read-only Git access. Use no image updater.
- Select platform and app definitions from the root Application. Exclude k3d.
- Use Kustomize for workloads and pinned Helm charts for upstream software.
- Enable auto-sync, self-heal, prune, bounded retries and `allowEmpty: false`.
- Require operator approval to delete namespaces, PVCs or unique state.
- Check StatefulSet retention, volume reclaim and cascading deletes separately.

An empty-render guard cannot protect a single deleted PVC.

Argo CD outages pause sync. Running workloads continue.

- Keep failures visible. Check health and events before retry or revert.
- For maintenance, pause the controlling sync, update Git, then resume.
- Reverts need retained images. They cannot undo database writes.

## ARCH-005 — Credentials and administration

Mechanism: restrict each credential to its consumer.

Requires ARCH-001, Sealed Secrets, GHCR and SSH.

- Seal on the workstation for one cluster, namespace and name.
- Commit only SealedSecrets. Use separate sealing keys for k3d.
- The controller creates database, provider, Grafana and pull Secrets.
- Use read-only `imagePullSecrets` per namespace. Keep CI keys out of pods.
- Back up private sealing keys off-host after each renewal. Test recovery.
- Restore keys before reconciling existing ciphertext.

Expose only SSH and web traffic. Tunnel the Kubernetes API over SSH.

Use a dedicated kubeconfig context. Verify the API certificate.

Bind Argo CD, Grafana and Prometheus port forwards to loopback.

## ARCH-006 — Public HTTP routing

Interface: preserve public URLs and TLS through Caddy in `edge`.

Requires ARCH-001, ARCH-007, DNS and ACME.

- Use one `Recreate` Deployment, a Caddyfile ConfigMap and an ACME PVC.
- Reissue certificates. Expose TCP 80/443 and UDP 443 via ServiceLB.
- Use a LoadBalancer Service and namespace-qualified upstream Service names.
- Redirect `www` permanently to each canonical host. Keep path and query.
- Deny private paths before matching public routes.

| Host | Upstream | Deny |
| --- | --- | --- |
| `jedski.pl` | Homepage:3000 | `/metrics`, `/grafana`, `/grafana/*` |
| `obiad.jedski.pl` | Frontend or API:8080 | `/metrics*`, `/health` |
| `changes.jedski.pl` | Frontend:80 | `/metrics*`, `/healthz` |

Route Obiad `/api/*` to the backend and other public paths to the frontend.

Changes proxies backend calls through its frontend.

Remove Grafana's public route, Caddy credentials and subpath dependency.

## ARCH-007 — Network isolation

Mechanism: replace Compose networks with explicit traffic rules.

Requires ARCH-001, Kubernetes NetworkPolicy and cluster DNS.

Platform namespaces: `argocd`, `sealed-secrets`, `edge`, `observability`.

Deny ingress and egress by default in `homepage`, `obiad` and `changes`.

Allow both ends of each restricted connection.

| Caller | Destination |
| --- | --- |
| Caddy | ARCH-006 upstreams only |
| Prometheus | ARCH-010 scrape targets |
| Changes frontend | Changes backend, TCP 8080 |
| Backends and Obiad setup | Own PostgreSQL, TCP 5432 |
| Pods that need DNS | Cluster DNS, UDP/TCP 53 |
| Changes backend | Public HTTPS, TCP 443 for OpenAI and Gemini |

Exclude cluster and private addresses from HTTPS egress.

NetworkPolicy filters ports, not hostnames or paths. Guard HTTP routes in Caddy.

## ARCH-008 — Persistent state and recovery

Data: preserve unique state during the in-place migration.

Requires ARCH-001, ARCH-005 and K3s local-path storage.

Obiad and Changes each own a single-replica PostgreSQL StatefulSet and PVC.

Use PVCs instead of host paths. Local disks survive pod loss, not node loss.

| Owner | Transfer policy |
| --- | --- |
| Changes | Restore the database and audio as one pair before startup. |
| Obiad | Rebuild from the pin only after ruling out unique data. |
| Caddy | Persist new ACME state. Retain old volumes for rollback. |
| Grafana | Restore provisioning from Git. Recreate users and settings. |
| Prometheus | Discard old metrics. Start with a new PVC. |
| Operator | Secure credentials and sealing keys outside Git. |

Stop Changes writers. Copy a consistent dump and all audio to the workstation.

Include `.identity`. Its value must match the database volume ID.

Retain original volumes through acceptance. No recurring off-site backup exists.

Node loss can erase all later writes. No recovery time is guaranteed.

## ARCH-009 — Release execution

Collaboration: keep setup, schema changes and writers in order.

Requires ARCH-004, ARCH-005, ARCH-007 and ARCH-008.

Argo CD orders Jobs and workloads. Kubernetes gates rollout on readiness.

### Homepage

Bundle posts, CV and static files. Roll pods without a content mount.

### Obiad

- Advance `obiad-data` manually. Require a clean checkout at the exact pin.
- Review publication rights at pin change and release PR.
- Remove `OBIAD_ACCEPTED_DATA_COMMIT`. Retain metadata and catalog checks.
- Check minimum meal count and recipe and photo checksums.
- Cache photo layers. Compile animations with the frontend.
- Treat browser assets as public even when the image is private.

Run preflight before mutation. Wait for PostgreSQL, then run the setup Job.

The Job provisions roles, migrates and loads the catalog before backend rollout.

Wait for backend readiness before frontend rollout. Failure blocks dependents.

A failed Job cannot undo writes. Stop old writers for incompatible changes.

### Changes

Restore PostgreSQL and audio first. Check volume identity before startup.

Use one `Recreate` backend with its file lock and recovery. Tolerate downtime.

Serve the frontend separately. Roll it only when versions are compatible.

## ARCH-010 — Observability

Module: preserve dashboards and scrape jobs within the host budget.

Requires ARCH-005, ARCH-007, ARCH-008, Prometheus, Grafana and node-exporter.

- Run standalone Prometheus with Kubernetes discovery in `observability`.
- Run node-exporter as a DaemonSet. Provision Grafana from Git.
- Scrape `homepage-web`, `obiad`, `changes` and `node-exporter` every 15s.
- Scrape the two backends directly. Preserve labels and test dashboard queries.
- Target 15 days of metrics. A measured disk cap takes precedence.

## ARCH-011 — Infrastructure validation

Mechanism: reject unsafe changes before merge. Test runtime behavior separately.

Requires ARCH-003, ARCH-004, GitHub Actions and local k3d.

- Lint YAML and Markdown. Render Kustomize and Helm inputs.
- Run Kubeconform with matching Kubernetes and custom resource schemas.
- Scan with Trivy and Gitleaks. Check release groups and immutable image refs.
- Give public PRs no production credentials or write tokens.

Test pulls, networks and recovery in k3d. Check host limits on the VPS.

## Decision index

Numbers refer to the approved choices, not deployment progress.

| ID | Choice | Coverage |
| --- | --- | --- |
| 01 | One K3s host | ARCH-001 |
| 02 | Planned downtime | ARCH-008, phase 7 |
| 03 | Copy unique state only | ARCH-008 |
| 04 | Separate databases | ARCH-008 |
| 05 | One migration copy | ARCH-008 |
| 06 | Keep Caddy | ARCH-006 |
| 07 | One GitOps repository | ARCH-004 |
| 08 | Operator merges digest PRs | ARCH-003 |
| 09 | Manual test bypass; only `master` promotes | ARCH-002 |
| 10 | GHCR digests | ARCH-002, ARCH-003 |
| 11 | Six private packages | ARCH-002 |
| 12 | Sealed Secrets and encryption at rest | ARCH-005 |
| 13 | Audit public Git history | ARCH-003, phase 1 |
| 14 | CI proposes; Argo CD deploys | ARCH-003, ARCH-004 |
| 15 | Drop duplicate approval, keep integrity checks | ARCH-009 |
| 16 | Dedicated GitHub App | ARCH-003 |
| 17 | Scan manual builds too | ARCH-002 |
| 18 | Kustomize and Helm | ARCH-004 |
| 19 | Explicit ingress and egress | ARCH-007 |
| 20 | Private dashboards over SSH | ARCH-005 |
| 21 | Auto-sync with deletion guards | ARCH-004 |
| 22 | Per-app rollout policy | ARCH-009 |
| 23 | Rehearse before downtime | ARCH-001, ARCH-011 |
| 24 | Local Compose | ARCH-001 |
| 25 | Restrict private build data to `master` | ARCH-002 |
| 26 | Manual data pin and independent checks | ARCH-009, phase 2 |
| 27 | Immutable Homepage content | ARCH-009 |
| 28 | Keep existing monitoring | ARCH-010 |
| 29 | Static CI and local runtime checks | ARCH-011 |
| 30 | Existing VPS budget | ARCH-001 |
| 31 | No high availability | ARCH-001 |
| 32 | Manual bootstrap, declarative workloads | ARCH-001, ARCH-004 |
| 33 | Nine gated phases | [Migration plan][plan] |
