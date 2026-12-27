# Operate infra-vps

Run commands from a reviewed `infra-vps` checkout. Use Python 3.10 or later.

Run `python3 -m scripts.ops --help` from the repository root to list commands.

## Check the public sites

Install `curl`. No cluster access is necessary.

```sh
python3 -m scripts.ops routes
```

Expect three `OK` lines. Stop on a TLS, redirect or private route failure.

## Check the cluster

Use Git and `kubectl`. Obtain a trusted kubeconfig outside the checkout.

Verify the current context before you export it. Keep cluster access private.

Argo CD Core needs a context with `argocd` as its default namespace.

```sh
kubectl config get-contexts
export CTX="$(kubectl config current-context)"
python3 -m scripts.ops --context "$CTX" status
```

Expect six `Synced`, `Healthy` applications at the merged `master` revision.

Check the five bound claims and the single ready Changes API replica.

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

Expect Homepage, Obiad, Changes, node exporter and Argo CD to report `up`.

Use **VPS overview** for host resources, errors and Argo CD syncs.

Select an app dashboard for product activity and request performance.

Counts estimate events in the selected range. They do not identify visitors.

Sync markers include configuration changes, not only new images.

### Enable monitoring on an existing cluster

Deploy the Homepage image with `/healthz` before changing the readiness path.

Deploy the instrumented Changes image to populate the recording panels.

Upgrade the pinned Argo CD chart once to enable private controller metrics.

Use the bootstrap values and sync template. Keep the existing release name.

```sh
charts=$(mktemp -d)
python3 -m scripts.charts "$charts"
helm upgrade argocd "$charts/argocd.tgz" --kube-context "$CTX" \
  -n argocd --wait -f bootstrap/argocd/values.yaml \
  --set-file vpsSyncTemplate=bootstrap/argocd/vps-sync.tpl
```

Check all five targets after two scrapes.

## Deploy a release

Review the release bot PR. Match each digest to the verified source run.

Merge after CI passes. Argo CD reads `master` and deploys automatically.

Run `status` and `routes`. A normal release needs no explicit sync or restart.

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

Enter both current keys at the hidden prompts. Expect ten successful checks.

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
