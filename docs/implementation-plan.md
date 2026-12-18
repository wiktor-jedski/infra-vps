# VPS implementation plan

Phase 1 in progress. The [architecture](architecture.md) defines the target.

Record each gate. Stop on failure. Keep Compose online through phase 6.

## Phase 1 — Foundation

ARCH-003, ARCH-004, ARCH-011. No production changes.

### Audit public access

`infra-vps` is already public. Audit all branches, tags and published artifacts.

- Check visibility, permissions, plan limits and Actions budgets in each repo.
- Default branches: `master` for apps and `infra-vps`, `main` for `obiad-data`.
- Review author emails, commits, PR comments, logs and generated files.
- Exclude overrides, secrets, SSH data, backups and kubeconfigs. Test ignores.
- Rotate exposed keys first. Get approval before rewriting history.
- Keep Compose, its `default` network and provisioning intact.

### Target layout

| Path | Contents |
| --- | --- |
| `bootstrap/k3s/`, `bootstrap/argocd/` | Pins and install inputs |
| `argocd/applications/` | Root and child Applications |
| `platform/caddy/`, `platform/observability/` | Routing and monitoring |
| `apps/homepage/`, `apps/obiad/`, `apps/changes/` | Manifests and digests |
| `.github/workflows/` | CI checks |
| `docs/` | Design, runbooks and evidence |

### Run the infrastructure checks

Use Linux x86-64, Python 3.12 or 3.14 with `venv`, and Docker Compose.

Run from the root of a full checkout:

```sh
tools=$(mktemp -d)
bash scripts/install-tools.sh "$tools"
PATH="$tools/bin:$PATH" python3 scripts/validate.py
```

CI checks merge history. For the full audit, fetch all branches and tags first.

```sh
"$tools/bin/gitleaks" git --redact --ignore-gitleaks-allow \
  --log-opts='--all --full-history -m'
```

- Run ARCH-011 checks without cluster access. Lint Markdown separately.
- Separate Helm charts from Kustomize builds. Commit values and dependencies.
- Validate rendered objects, not patches or values. Match schemas to pinned K3s.
- Require matching `schemas/<group>/<lowercase-kind>_<version>.json` files.
- Check remote charts and release groups as their definitions land.

### Protect `master`

- Default Actions to read-only. Disable PR approval by Actions.
- Deny fork runs secrets and write tokens. Keep PR code out of privileged jobs.
- Verify protections before storing CI keys. Stop if a free safe path is absent.

Open the foundation PR. Wait for **Validate infrastructure**.

As repository admin, list rulesets. Create one only if no equivalent exists.

```sh
repo=repos/wiktor-jedski/infra-vps
gh api "$repo/rulesets"
gh api --method POST "$repo/rulesets" --input .github/master.ruleset.json
gh api "$repo/rules/branches/master"
```

Require current PRs and checks from GitHub Actions (App ID `15368`).

Block force pushes, deletion and bypasses. The operator reviews bot PRs too.

**Gate:** Complete the audit. Verify rejection without attempting a merge.

- Test bad YAML, invalid resources, unsafe config and a synthetic secret.
- Check fork permissions. Fix the PR and confirm required checks pass.

## Phase 2 — Image pipelines

ARCH-002, ARCH-009. Exercise every trigger in the build matrix.

- Homepage: build `web/Dockerfile` independently of the test stage.
- Run `bun test --coverage` in CI. Package `web/posts` and `web/public`.
- Keep local development mounts. Test private pulls without mounts.
- `obiad-data`: test Python and catalog export on a clean checkout. No release.
- Obiad: keep frontend, backend, E2E and performance tests.
- Use synthetic data for PRs. Verify the private pin for trusted releases.
- Apply ARCH-009 checks in `deploy/setup.sh`. Verify photo layer reuse.
- Changes: keep `scripts/tests.py`, PostgreSQL, audio and proxy tests.
- Verify browser routing through Compose.
- Build both Changes images without recordings, provider keys or live services.

**Gate:** Pull all six private packages by digest with read-only credentials.

Test push success and failure, manual bypass and rejection of unsafe images.

Verify off-branch builds cannot publish. Keep image tarballs out of artifacts.

## Phase 3 — Deployment automation

ARCH-002, ARCH-003, ARCH-011. Keep production sync off.

1. Register the scoped App. Issue tokens only in the trusted promotion job.
2. Populate `apps/` Kustomize `images` lists from the phase 2 releases.
3. Check package names, full digests, app scope and release completeness.
4. Verify registry contents in trusted CI. Publish no private logs.
5. Review the source run. Public checks can compare references only.

**Gate:** Merge a verified initial bot PR. Confirm the bot cannot push directly.

- Reject partial and mixed releases. Show skipped tests on manual releases.
- Failed scans, partial pushes and experimental builds must produce no PR.

## Phase 4 — Kubernetes manifests

ARCH-001, ARCH-004 through ARCH-011. Keep Compose available for rollback.

- Pin K3s and charts. Record Helm ownership, root handoff and sync controls.
- Apply ARCH-007 policies. Set probes, security contexts and measured budgets.
- Separate roles and namespaces. Seal only rehearsal credentials at this stage.
- Define both databases, Services and claims for audio, ACME and metrics.
- Commit a restore hold: start storage and PostgreSQL without Changes writers.
- Verify self-heal respects the hold. Check retention and reclaim policies.
- Run repeatable Obiad setup only on release input changes. Enforce ARCH-009.
- Plan maintenance for incompatible schemas. Test controlled Caddy reloads.
- Limit Kubernetes discovery permissions. Remove Grafana's public root URL.
- Keep local Compose tests independent of production networks and credentials.

**Gate:** Render a clean checkout. Pass phase 1 checks on the full release.

Verify digests, restore hold, deletion guards and private admin listeners.

## Phase 5 — Disposable k3d rehearsal

ARCH-001, ARCH-004 through ARCH-011. Match the production K3s version.

Use a separate context, root, local names, ports, keys and disposable data.

Use read-only pulls. Avoid production certificates and paid providers.

| Exercise | Verify |
| --- | --- |
| Sync | Roll out a PR, heal drift, prune a test object and revert. |
| Failure | Bad images and failed Jobs stay visible and block dependents. |
| Deletion | Protect PVCs and namespaces on empty render or parent deletion. |
| Keys | Reject wrong keys and namespaces. Restore keys and decrypt. |
| Registry | Pull private images on a cold node. |
| Network | Test ARCH-006 routes and ARCH-007 allows and denials from pods. |
| Obiad | Load and update recipes and art. Reject corruption before writes. |
| Changes | Restore offline. Replace pods. Check playback and one writer. |
| Identity | Reject missing or mismatched `.identity`. |
| Monitoring | Check four jobs, dashboard queries, storage and private access. |

**Gate:** Bootstrap, recover, tear down and repeat from a clean context.

Record failures and fixes. Check firewall, disk, DNS and ACME on the VPS.

## Phase 6 — Production preparation

ARCH-001, ARCH-005, ARCH-008. Keep production online and unchanged.

Write the runbook from rehearsal. Name each host, context and mutation.

Give each step a purpose, command, expected result, failure action and rollback.

Cover key renewal, recovery, failed sync and cleanup. Keep host details private.

1. Inventory OS, CPU, RAM, disk, ports, firewall, DNS, routes and app behavior.
2. Record Docker volumes, image digests, PostgreSQL versions and data sizes.
3. Budget for rehearsal peaks, unpacked images, retained data and restore space.
4. Stop if space is short. Preserve rollback data. Skip paid upgrades.
5. Verify Obiad is reproducible. Save credentials and the original Caddy state.
6. Preserve exact Compose revisions, images, config and volume maps.
7. Test a secure workstation copy, checksums and isolated restore.
8. Schedule the writer shutdown and final copy. Mark the last safe rollback.

**Gate:** Verify capacity, recovery, SSH, bootstrap inputs and GHCR pulls.

Confirm the downtime window and accept the lack of recurring off-site backups.

## Phase 7 — Operator-led production migration

ARCH-001, ARCH-004 through ARCH-010. Run manually. Keep SSH open throughout.

1. Block public traffic. Drain work. Stop every Changes writer.
2. Dump live PostgreSQL. Copy the dump and all audio, including hidden files.
3. Check hashes, identity and restore. On failure, restart Compose and stop.
4. Stop Compose. Keep volumes. Free ports 80/443. Preserve SSH through firewall.
5. Install K3s. Check node readiness, policies, storage and tunneled API access.
6. Install Argo CD and Sealed Secrets. Back up production keys off-host.
7. Merge reviewed ciphertext. Verify the root selects the hold before applying.
8. Sync prerequisites. Restore Changes before backend startup.
9. Check identity, ownership, permissions and counts. Run Obiad setup in order.
10. Check readiness. Lift the hold via Git. Keep public writes blocked.
11. Test apps, private dashboards and TLS. Accept data before reopening traffic.
12. Record when writes resume.

### Rollback during cutover

Never let both stacks write. Stop sync and new writers before rollback.

- Before new writes, free K3s ports and restore the phase 6 Compose stack.
- Check routes, data and audio before reopening traffic.
- After new writes, capture and verify a fresh database and audio pair.
- Prove schema compatibility before transfer. Never reuse stale volumes.
- If transfer is unsafe, keep writes off and repair Kubernetes.

**Gate:** One healthy stack serves TLS. Audio matches data. Rollback is viable.

## Phase 8 — Production verification and cleanup

- Test domains, redirects, TLS and denials externally. Verify admin tunnels.
- Check posts, CV, recipe search and art, sign-in and existing audio playback.
- Verify a controlled write persists. Compare metrics with phase 6 estimates.
- Check node health, disk, restarts and peak memory.
- Ship a low-risk change through CI, GHCR, PR and Argo CD. Check live digests.
- Roll back a compatible release via Git without SSH deployment commands.
- After acceptance, retire old production instructions and overrides.
- Check network consumers first. Keep local Compose workflows and tests.
- Require approval to destroy volumes, keys or the last recovery copy.

**Gate:** Verify deploy, rollback and local development. Record deviations.

## Phase 9 — Portfolio presentation

Update the diagram and status to match production. Link runbooks and decisions.

Show a release PR, rejected change, network denial, recovery and rollback.

Redact personal data, private logs, credentials and cluster access details.

Distinguish rehearsal from production. Explain host risks and private pulls.

**Gate:** Trace a release and repeat k3d without production secrets.

## Deferred work

| Revisit | When |
| --- | --- |
| Encrypted Restic backups and paired restore tests | Storage fits the budget. |
| Traefik, Gateway API, cert-manager | Caddy parity is proven. |
| CloudNativePG | Database operations need an operator. |
| Scheduled Trivy scans | Check for flaws disclosed after publication. |
| Argo CD Image Updater | It preserves release groups and bypass flags. |
| Prometheus Operator, ServiceMonitors, kube-state-metrics | Capacity permits. |
| Alertmanager | Thresholds warrant action. |
| Loki and OpenTelemetry | Diagnostic value justifies cost. |
| k3d in CI | Rehearsals are reliable and isolated. |
| Domain-aware egress | Port rules are insufficient. |
| Tailscale | SSH tunnels impede access. |
| Ansible | Manual provisioning is proven. |
| Multi-node HA | Independent hosts fit the budget. |
