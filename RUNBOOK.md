# Operate infra-vps

Run commands from a reviewed `infra-vps` checkout. Use Python 3.10 or later.

Run `python3 -m scripts.ops --help` from the repository root to list commands.

## Check the public sites

Install `curl`. No cluster access is necessary.

```sh
python3 -m scripts.ops routes
```

Expect four `OK` lines. Stop on a TLS, redirect or private route failure.

## Check the cluster

Use Git and `kubectl`. Obtain a trusted kubeconfig outside the checkout.

Verify the current context before you export it. Keep cluster access private.

Argo CD Core needs a context with `argocd` as its default namespace.

```sh
kubectl config get-contexts
export CTX="$(kubectl config current-context)"
python3 -m scripts.ops --context "$CTX" status
```

Expect seven `Synced`, `Healthy` applications at the merged `master` revision.

Check the five bound claims. Changes API and Achtung need one ready pod each.

If sync fails, check events privately. Never post raw logs or Secret data.

## Open a dashboard

Run one command per terminal. Select the same context in each terminal.

```sh
python3 -m scripts.ops --context "$CTX" grafana
python3 -m scripts.ops --context "$CTX" prometheus
```

Wait for `Forwarding from`. Open the printed loopback URL. Use Ctrl+C to stop.

If a pod restarts, stop the old forward. Wait for readiness and run it again.

With Prometheus open, run this in another terminal after two scrapes:

```sh
python3 -m scripts.ops metrics
```

Expect Homepage, Obiad, Changes, Achtung and node exporter to report `up`.

Use **VPS overview** for scrape health, host resources and application errors.

Select an app dashboard for product activity and request performance.

Counts estimate events in the selected range. They do not identify visitors.

### Enable monitoring on an existing cluster

Deploy the Homepage image with `/healthz` before changing the readiness path.

Deploy the instrumented Changes image to populate the recording panels.

Merge the dashboard changes after both app releases. Argo CD syncs them.

## Deploy a release

Review the release bot PR. Match each digest to the verified source run.

Merge after CI passes. Argo CD reads `master` and deploys automatically.

Run `status` and `routes`. A normal release needs no explicit sync or restart.

### Activate Achtung

Register the private image first. Approve the bot's first digest PR.

Base the workload branch on that merge. Do not edit the image component.

Point `achtung.jedski.pl` and `www.achtung.jedski.pl` at the VPS.

Check TCP 80 and 443. Caddy needs the client IP for traffic limits.

Use the reviewed branch and the read-only GHCR token at the hidden prompt:

```sh
python3 -m scripts.ops --context "$CTX" seal achtung/ghcr
python3 -m scripts.ops --context "$CTX" check-secrets
```

Include only the sealed pull credential in the workload PR. Run validation.

Before sync, ensure the `achtung` namespace exists for the Helm bindings.

Update both controllers with the pinned charts and bootstrap values.

- Sealed Secrets must watch `achtung` and bind `secrets-unsealer` there.
- Argo CD needs `--set-file vpsSyncTemplate=bootstrap/argocd/vps-sync.tpl`.
- Check the `vps-sync` Role and RoleBinding in `achtung` before approval.

After sync, verify that the controller created the private pull Secret:

```sh
kubectl --context "$CTX" -n achtung get sealedsecret ghcr
kubectl --context "$CTX" -n achtung get secret ghcr -o name
```

If `SYNCED` is empty, check the controller watch list before replacing tokens.

### Check an Achtung release

Approve each merge only after active matches can end. Do not scale up.

A replacement ends all rooms. Clients must reload. No state persists.

After sync, compare the running image digest with the approved pin:

```sh
kubectl --context "$CTX" -n achtung get pods \
  -o 'custom-columns=IMAGE:.status.containerStatuses[*].imageID'
```

Open <https://achtung.jedski.pl> in two browsers. Join one room over `/ws`.

Check that old sessions fail after replacement. Play a new round.

Only Caddy can reach port 8080. It replaces untrusted `X-Forwarded-For`.

Keep `/healthz`, `/readyz` and `/metrics` on port 9090. Expect public 404s.

Check `routes`, `metrics` and **Achtung** in Grafana. Verify player counts.

Use per-slot p99 tick time, missed ticks and dropped time to find delays.

If a rollout fails, stop promotion. Release known-good code through review.

### Check Achtung performance

Reserve the VPS and a separate load generator. End all active matches first.

The default limit is 32 connections per IP. One generator needs 80.

For this window only, review and merge these ConfigMap literals:

```yaml
- ACHTUNG_CONNECTIONS=80
- ACHTUNG_SEED=367
```

Wait for sync. Run from the matching `achtung` revision on the generator:

```sh
make generate
go run ./cmd/load --endpoint wss://achtung.jedski.pl/ws
```

Expect 40 players and 40 viewers. Measure 10 minutes after a 30 s warm-up.

Record the CPU, RAM, container limits, CPU use and peak cgroup memory.

Check each slot below 2 ms p99. Check peak memory below 256 MiB.

Record missed ticks and traffic. Process RSS alone cannot prove peak use.

Remove both literals by reviewed PR. Verify sync before reopening the game.

Open `/benchmark` in Chromium on the desktop and Android phone.

Run the 60 s replay. Record hardware, software, display rate and frame rate.

### Retry a failed sync

Fix the cause first. Install the Argo CD CLI. Check out the merged commit.

```sh
git switch master
git pull --ff-only origin master
python3 -m scripts.ops --context "$CTX" sync homepage
```

Confirm the revision and type the context name. Check `status` again.

For Obiad, inspect prior database writes first. Never replay a partial setup.

Stop if a setup Job exists. The tool will not delete or rerun that Job.

## Replace provider credentials

Use `kubeseal` and PyYAML. Keep credentials and key files outside Git.

Start on current `master`. Review the scripts before entering any credentials.

```sh
git switch -c update-providers
python3 -m scripts.ops --context "$CTX" seal changes/changes-providers
python3 -m scripts.ops --context "$CTX" check-secrets
git diff --stat
```

Enter both keys at the hidden prompts. Expect eleven successful checks.

Review and submit only the selected ciphertext in a PR. Wait for sync.

Never use `seal all` for a single change. Sealing does not rotate DB roles.

After the merge, update `master`. Check the live Secret fields and types.

```sh
git switch master
git pull --ff-only origin master
python3 -m scripts.ops --context "$CTX" check-secrets --live
```

These checks cannot confirm that a provider accepts the key.

### Restart the consumer

First drain recording and deletion jobs. Expect a brief Changes API outage.

```sh
python3 -m scripts.ops --context "$CTX" restart changes/changes-api
```

Wait for rollout completion. Submit a goal and play its recording.

On failure, check the selected credentials. Avoid repeated restarts.

## Validate a change locally

Use Docker with Linux AMD64 support. Fetch full Git history for Gitleaks.

```sh
docker build --platform linux/amd64 -t infra-validator:local validation
bash scripts/validate.sh
```

Stop on any failed check. Keep scanner reports private until reviewed.
