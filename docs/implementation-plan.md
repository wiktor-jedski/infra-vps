# VPS implementation plan

**Status: approved sequence; implementation has not started.** The [architecture](architecture.md) defines the target and records the decisions. This plan defines what to change, what to verify and when to stop. It is not the command-by-command VPS runbook.

Complete each phase and record its evidence before starting the next. Keep Compose serving production through phase 6. The operator performs the production installation in phase 7. A failed gate stops progression; it does not justify weakening a control or deleting the previous deployment.

## Phase 1 — Foundation

**Scope:** `infra-vps` · ARCH-003, ARCH-004, ARCH-011

1. Inventory the current GitHub visibility, default branches, permissions, plan features and Actions budgets for the affected repositories. Confirm that the release branch really is `master`; do not inadvertently grant a different ref release privileges.
2. Before making `infra-vps` public, audit the full history, branches, tags, current files and any previously published logs or artifacts. Run Gitleaks and manually review infrastructure identifiers, personal data and generated files. Check actual ignore rules rather than relying on comments in `.env.example`. Exclude plaintext secrets, local overrides, kubeconfigs, private keys, backups and SSH details. If a credential was exposed, revoke or rotate it first. Stop for explicit approval of any history rewrite.
3. Keep the existing Compose and provisioning files usable. Introduce the target layout as its contents become available. Do not remove the Compose `default` network: it still carries Grafana traffic.
4. Add static GitHub Actions checks for infrastructure PRs. Validate YAML, render Kustomize and pinned Helm inputs, validate rendered schemas with Kubeconform, scan configurations with Trivy and check secrets with Gitleaks. Include release consistency checks as the image contract lands. Report unsupported schemas explicitly; do not silently skip all custom resources. Run without cluster credentials.
5. Publish only after the audit passes. Require PRs and passing checks on `master`, including bot changes. No second reviewer requirement or deployment bot bypass. Verify the available GitHub controls before storing any privileged CI key. If a private repository lacks the needed protection on the current plan, stop that release path until a no-extra-cost secure alternative is agreed.

| Target path in `infra-vps` | Responsibility |
| --- | --- |
| `bootstrap/k3s/`, `bootstrap/argocd/` | Version pins, safe bootstrap inputs and operator instructions |
| `argocd/applications/` | Root and child Application definitions |
| `platform/caddy/`, `platform/observability/` | Shared routing, certificates, metrics and dashboard provisioning |
| `apps/homepage/`, `apps/obiad/`, `apps/changes/` | Workload manifests, image digests, policies and encrypted credentials |
| `.github/workflows/` | Static validation and release checks |
| `docs/` | Architecture, implementation plan, future runbooks and verified evidence |

**Exit gate:** A clean history review precedes publication. Demonstrate a passing PR and rejection of invalid YAML, an invalid rendered resource, a security violation and a synthetic secret finding. Confirm untrusted PRs cannot obtain a write token or sensitive secrets. Confirm required checks block a bad merge. No production changes.

## Phase 2 — Image pipelines

**Scope:** `homepage`, `obiad`, `obiad-data`, `changes` · ARCH-002, ARCH-009

Reproduce the trigger matrix in ARCH-002. Separate PR tests, trusted release builds and unprivileged manual builds. Restrict publish permissions to trusted jobs. Build for the verified VPS architecture. Scan before pushing, publish by digest to private GHCR packages and summarize results without leaking private inputs. Avoid exporting image tarballs as Actions artifacts. Keep prior production images available for rollback.

| Repository | Changes | Verification |
| --- | --- | --- |
| `homepage` | Add Actions. Separate `web/Dockerfile` production inputs from the `tester` dependency so manual builds can skip tests. Keep `bun test --coverage` in normal CI. Package `web/posts` and `web/public`; retain development mounts only locally. | Start the production image without mounts. Request a post, its assets and the CV. Change content and verify the new image serves it. |
| `obiad-data` (private submodule) | Add independent Python tests and clean-checkout catalog export/validation. Keep the pin update manual. No image or automatic promotion. | Invalid data fails CI. A data-only commit cannot deploy. Updating the parent pin selects the exact reviewed revision. |
| `obiad` | Preserve backend, frontend, E2E and performance checks. Add push and manual paths. Prepare the real release from the pinned private submodule only in trusted `master` builds. Extend the synthetic assets for non-production Docker builds. Package backend, frontend and setup together. Separate stable photos from changing application layers. | Build all three targets with synthetic data without private access. Reject dirty or mismatched production data and corrupted assets. Check that a code-only change can reuse the unchanged photo layer. |
| `changes` (private) | Add Actions for the existing controlled suites in `scripts/tests.py`, including PostgreSQL, browser and Compose routing coverage. Build frontend and backend without production keys, audio or database contents. | Both images start with isolated test inputs. Existing controlled tests pass. Neither testing nor building requires live provider credentials. |

Remove `OBIAD_ACCEPTED_DATA_COMMIT` from Obiad's validator, Compose configuration, environment example, affected tests and deployment documentation. Do not remove release validation from `deploy/setup.sh`. Keep the pinned revision, checksums, recipe index, catalog IDs, minimum meal count and photo verification. Document publication-rights review at the submodule update. Check that the retained Compose path remains usable during the transition.

**Exit gate:** Verify normal success, failed tests, manual `master` bypass and manual non-`master` builds. A failed test prevents automatic publication. A fixable HIGH/CRITICAL finding or secret blocks all release paths, including manual builds. Unfixed findings remain visible. Confirm all six packages reject anonymous pulls and work with read-only credentials. No production pointer changes yet.

## Phase 3 — Deployment automation

**Scope:** application workflows, GitHub App settings, `infra-vps/apps/` and CI · ARCH-002, ARCH-003, ARCH-011

1. Register the dedicated GitHub App, restrict installation to `infra-vps` and grant only the permissions in ARCH-003. Store the private key in protected release settings. Grant no cluster access. Use a short-lived installation token only for the promotion job.
2. Establish each application's actual Kustomize `images` list from phase 2 digests. These are the files the phase 4 workloads will consume. Do not connect a production reconciler yet.
3. Publish one proposal per complete release: Homepage (one image), Obiad (three), Changes (two). Include the test/bypass status, build revision and digest mapping. Include Obiad's data revision, not the contents of its private repository. Do not copy private logs into a public PR.
4. Check allowed package names, full digest format, application scope, completeness and consistency with the originating release. Keep private-registry verification in the trusted workflow. Public static checks can compare proposed references but cannot independently attest to private image contents. Require the operator to review the originating run before merge.

**Exit gate:** Exercise a real bot PR and required checks. A partial push, failed scan or experimental build produces no deployment PR. A manual `master` build clearly reports skipped tests. Reject an incomplete or mixed release. Confirm the bot cannot push to protected `master`. Merge a verified initial set before wiring the workloads.

## Phase 4 — Kubernetes manifests

**Scope:** `infra-vps`, with local Compose adjustments in application repositories · ARCH-001, ARCH-004 through ARCH-011

- **Bootstrap:** Pin compatible K3s and Helm chart versions. Record manual Helm ownership of bootstrap installations and the root Application handoff. Configure non-HA Argo CD with bounded retries, auto-sync, self-heal, prune and `allowEmpty: false`. Protect namespaces, PVCs and cascading deletion paths. Specify how to suspend and resume reconciliation.
- **Isolation:** Define the seven namespaces and the ARCH-007 traffic matrix. Configure probes, security contexts, measured resource requests and suitable memory limits. Keep application credentials separate by namespace and role. Create only local rehearsal ciphertext at this stage; never use production keys for k3d.
- **Storage:** Define two independent PostgreSQL StatefulSets, claims for Changes audio, Caddy state and Prometheus data, and the required Services. Check reclaim and retention settings. Define a reviewed, Git-controlled migration state that starts storage and PostgreSQL but keeps Changes writers stopped until the restore is accepted. Self-healing must not undo the hold.
- **Ordering:** Encode readiness and sync ordering, including Obiad preflight, PostgreSQL, a repeatable release-specific setup Job, backend and then frontend. The Job must run when release inputs change, not on every unrelated sync. A failed Job blocks dependent updates. Plan a maintenance path for incompatible changes. Use `Recreate` for Caddy and the Changes backend; use rolling updates where compatible.
- **Edge:** Translate the existing Caddyfile to Kubernetes DNS, preserve canonical URLs and blocked internal paths, remove public Grafana access, and configure ServiceLB and certificate persistence. Arrange a controlled Caddy reload or replacement on configuration changes.
- **Monitoring:** Adapt the existing Prometheus jobs and Grafana provisioning. Replace static Compose DNS targets with Kubernetes discovery and narrowly scoped discovery permissions. Preserve dashboard queries and job labels. Remove Grafana's old public root URL and subpath assumption. Bound disk use.
- **Development:** Preserve local Compose and its tests without requiring production proxy networks, private production credentials or Kubernetes. Keep the old production definitions accessible for rollback until phase 8.

**Exit gate:** Render the complete graph from a clean checkout. All checks from phase 1 pass against the actual manifests and charts. Verify the rendered image references equal the approved sets. Review the initial restore hold, persistent resource protections and absence of public administrative listeners before rehearsal.

## Phase 5 — Disposable k3d rehearsal

**Scope:** `infra-vps` local rehearsal instructions and minimal overrides · ARCH-001, ARCH-004 through ARCH-011

Create a disposable cluster with a matching K3s version, dedicated context, local ports, local names, isolated sealing keys and non-production credentials. Keep the rehearsal target separate from the production root. Use read-only registry access and disposable data. Do not issue production certificates or contact paid providers. Exercise the bootstrap from a clean workstation context, then tear down and repeat.

| Exercise | Required result |
| --- | --- |
| GitOps release and failure | A reviewed digest change rolls out. Manual drift heals. A harmless removed resource prunes. A broken image or failed Job stays visible and blocks dependent rollout. Revert to a retained compatible release. |
| Deletion safeguards | In the disposable cluster, test a removed PVC, protected namespace, empty render and parent deletion path. No protected data disappears automatically. |
| Credentials | A wrong namespace or key cannot decrypt a secret. Restore rehearsal sealing keys and recover ciphertext. Test private pulls on a node without the image cached. |
| Networking | Test allowed traffic and denials from representative pods. Verify DNS, application-to-database isolation, monitoring, external HTTPS restrictions and every public routing rule in ARCH-006. |
| Obiad | Load a known catalog, verify recipes and artwork, update the release, reject a corrupted release before mutation and verify setup ordering. |
| Changes | Restore a disposable database and complete paired audio directory while the backend is stopped. Verify playback and persistence after pod replacement. Confirm missing or mismatched `.identity` fails closed. Observe a rollout without two writers. |
| Observability | Check all four scrape jobs, sample dashboard queries, private access and storage persistence. |

**Exit gate:** A fresh rehearsal, recovery exercise and teardown succeed with recorded outcomes. Capture actual failure symptoms and corrective actions for the operator. Local success does not prove VPS firewall, disk capacity, public DNS or ACME behavior.

## Phase 6 — Production preparation

**Scope:** reviewed operator runbook, inventory, backup preparation and go/no-go decision · ARCH-001, ARCH-005, ARCH-008

Write the terse runbook from rehearsal. For every step give **purpose, workstation or VPS command, expected result, failure action and rollback**. Use explicit contexts and distinguish read-only inspection from mutation. Put secret values and host-specific details outside the public repository. Include key renewal and recovery, failed sync diagnosis, rollback and eventual cleanup.

1. While Compose is serving, inventory the actual OS, CPU architecture, RAM, disk, live ports, host firewall, DNS, Docker volumes, image references, PostgreSQL versions and data sizes. Record current routes and baseline functionality. Do not assume the old homepage sizing guide describes the live host.
2. Budget for K3s, Argo CD, both databases, monitoring, setup and rollout peaks, unpacked images, old Docker data and restore workspace. Compare rehearsal use with the live baseline. Stop if the current VPS cannot accommodate coexistence of retained data and the new deployment. Do not buy an upgrade or free space by deleting rollback data.
3. Confirm Obiad has no unique production state outside the reproducible release. Inventory credentials and preserve them securely. Save the original Compose revisions, exact images or recoverable image copies, configuration and volume mapping. Preserve the existing Caddy state. Confirm access to the prior deployment without relying on a mutable tag.
4. Prepare secure workstation storage, transfer integrity checks and restoration instructions. Take a preliminary backup and verify a local isolated restore. A copy made while Changes accepts writes is not the authoritative cutover pair. Schedule the final stopped-writer copy for phase 7.
5. Verify the bootstrap inputs, rollback access, SSH recovery route, GHCR pulls and intended maintenance window. Identify the last safe point for a simple rollback. Document the known lack of ongoing off-site backups.

**Exit gate:** Proceed only with a tested recovery procedure, sufficient measured capacity, retained old stack, verified credentials and operator readiness. No host configuration changes or service interruption yet.

## Phase 7 — Operator-led production migration

**Scope:** existing VPS, planned downtime · ARCH-001, ARCH-004 through ARCH-010

The operator executes the reviewed runbook manually. Keep a working SSH session throughout. Do not install K3s or change firewall rules as an unattended CI step.

1. Close public application traffic, drain work and stop all Changes writers. Keep PostgreSQL running long enough for a consistent dump. Copy the dump and complete audio tree, including hidden files, to the workstation. Verify transfer checksums, the `.identity` pairing and restorability before continuing. On failure, restart the untouched Compose stack.
2. Stop the remaining Compose workloads without deleting volumes. Confirm 80/443 are free. Preserve SSH access while applying host firewall rules. Install the pinned K3s configuration, then verify node readiness, network policy enforcement, storage and tunneled API access.
3. Install Argo CD and Sealed Secrets. Back up the production sealing keys off-host. Prepare namespace-specific encrypted credentials and merge reviewed ciphertext. Verify the root selects the intended migration state before applying it.
4. Reconcile platform prerequisites and storage. Restore Changes PostgreSQL and audio into their target volumes before allowing the backend to initialize. Verify identity, ownership, permissions and record counts. Run the Obiad release validation and setup sequence. Confirm readiness before enabling dependent workloads.
5. Release the migration hold through Git. Verify internal application behavior, private dashboards and external TLS. Keep general writes blocked until the operator accepts the restored state. Reopen traffic and record the time when new writes become possible.

### Rollback during cutover

- **Before new writes:** Stop reconciliation and the new writers, release the K3s public listeners and restore the preserved Compose stack with its original images, secrets, volumes and Caddy configuration. Verify routing, data and audio before reopening traffic. Never let both stacks write to the same data.
- **After new writes:** Stop writers again. Capture and verify the current paired database/audio state. Check schema compatibility before any reverse transfer. Do not switch to a stale Docker volume or assume a Git revert restores data. If a safe transfer is not proven, keep writes stopped and repair the Kubernetes deployment.

**Exit gate:** The intended release is healthy, only one stack serves traffic, Changes data and audio match, certificates work, and the old stack is still recoverable.

## Phase 8 — Production verification and cleanup

**Scope:** `infra-vps`, `homepage`, `obiad`, `changes` and VPS

- Externally verify all domains, redirects, TLS and blocked paths. Check the API and dashboards are unreachable publicly. Confirm SSH-tunneled administration and dashboard access.
- Check Homepage posts and CV, Obiad search and recipe artwork, Changes sign-in and existing audio playback. Verify a controlled write and persistence. Check metrics, node health, disk consumption, restarts and peak memory against phase 6 assumptions.
- Send a real low-risk application change through tests, scan, private publish, bot PR, merge and Argo CD. Verify the running digest and demonstrate a compatible Git rollback without SSH deployment commands.
- After acceptance, retire obsolete production Compose instructions, network dependencies and VPS overrides across repositories. Retain local Compose workflows and tests. Inventory remaining consumers before removing any network. Do not delete volumes, keys or the last recovery copy as routine cleanup. Obtain explicit approval for destructive retirement.

**Exit gate:** A routine deployment and rollback work from Git, public and administrative access match the design, and the local development workflows still work. Record any production differences before declaring migration complete.

## Phase 9 — Portfolio presentation

**Scope:** public `infra-vps` documentation

Update the architecture status and diagrams to reflect what actually runs. Link the public entry point to the runbooks, decisions and sanitized evidence. Show a release PR, a rejected unsafe change, a network denial, a recovery exercise and a rollback. Explain why the platform is non-HA, which state Git cannot recover and what remains host-specific. Redact personal data, private logs, credentials and cluster access details.

**Exit gate:** A reader can trace a source change to a running digest, explain the trust model and reproduce the local rehearsal without production secrets. Label any private-image prerequisites and distinguish local evidence from production evidence.

## Side quests — outside this migration

| Deferred work | When to revisit |
| --- | --- |
| Automated off-site backups and disaster recovery | When storage cost is acceptable. Consider encrypted Restic snapshots, paired database/audio backups and scheduled restore tests. No current RPO or RTO commitment. |
| Traefik, Gateway API and cert-manager | After routing parity is proven with Caddy. |
| CloudNativePG | When database operations justify an operator. |
| Scheduled Trivy rescans | To detect vulnerabilities disclosed after publication. |
| Argo CD Image Updater | If it can preserve complete release groups and test-bypass visibility. |
| Prometheus Operator, ServiceMonitors and kube-state-metrics | When richer Kubernetes metrics fit the resource budget. |
| Alertmanager and notification routing | Once actionable thresholds are known. |
| Loki logging and OpenTelemetry tracing | When troubleshooting needs justify their storage and runtime cost. |
| Ephemeral k3d integration tests in CI | After the local rehearsal is reliable and isolated from production credentials. |
| Domain-aware egress controls | If destination-level restrictions become necessary. |
| Tailscale | If SSH tunnels become impractical across devices. |
| Ansible host provisioning | After completing and understanding the manual host procedure. |
| Multi-node Kubernetes and high availability | When independent failure domains and extra capacity are available. |
