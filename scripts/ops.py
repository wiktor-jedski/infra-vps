"""Run day-to-day operations from the infra-vps checkout."""

import argparse
import json
import os
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path

from scripts import sealed
from scripts.release_spec import INFRA, require

APPS = ("homepage", "obiad", "changes", "achtung", "caddy", "observability")
DEPLOYMENTS = (
    "homepage/homepage-web",
    "obiad/obiad-web",
    "obiad/obiad-api",
    "changes/changes-web",
    "changes/changes-api",
    "achtung/achtung",
)
PORTS = {"grafana": 3000, "prometheus": 9090}


def routes():
    paths = {
        "jedski.pl": ("metrics", "metrics/", "healthz", "healthz/", "grafana", "grafana/", "grafana/login"),
        "obiad.jedski.pl": ("metrics", "metrics/", "metrics-test", "health"),
        "changes.jedski.pl": ("metrics", "metrics/", "metrics-test", "healthz"),
        "achtung.jedski.pl": ("metrics", "metrics/", "metrics-test", "healthz", "healthz/", "readyz", "readyz/"),
    }

    def request(url):
        return subprocess.check_output(
            [
                "curl",
                "-q",
                "-4sS",
                "--max-time",
                "10",
                "-o",
                os.devnull,
                "-w",
                "%{http_code} %{redirect_url}",
                url,
            ],
            text=True,
        ).split()

    for host, private in paths.items():
        root = f"https://{host}/"
        require(request(root) == ["200"], f"{host}: homepage failed")
        redirect = request(f"https://www.{host}/test?q=1")
        require(
            redirect[0] in ("301", "308") and redirect[1:] == [root + "test?q=1"],
            f"{host}: incorrect redirect",
        )
        for path in private:
            require(request(root + path) == ["404"], f"{host}/{path}: expected 404")
        print(f"{host}: OK")


def metrics():
    connection = HTTPConnection("127.0.0.1", 9090, timeout=8)
    try:
        connection.request("GET", "/api/v1/targets")
        with connection.getresponse() as response:
            require(response.status == 200, f"Prometheus returned HTTP {response.status}")
            targets = json.load(response)["data"]["activeTargets"]
    finally:
        connection.close()
    jobs = sorted((t["labels"]["job"], t["health"]) for t in targets)
    for job, state in jobs:
        print(job, state)
    require(
        jobs == [(name, "up") for name in ("achtung", "changes", "homepage-web", "node-exporter", "obiad")],
        "Missing, unexpected or unhealthy Prometheus targets",
    )


def confirm(context, prompt):
    require(sys.stdin.isatty(), "Use an interactive terminal for this operation.")
    require(
        input(f"{prompt}\nType the context name ({context}) to continue: ") == context, "Cancelled."
    )


def reviewed_app(k, app, restart):
    repo = f"https://github.com/{INFRA}.git"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    remote = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", repo, "refs/heads/master"], text=True
    )
    require(remote.split()[0] == revision, "Check out the current reviewed master commit first.")
    obj = json.loads(
        subprocess.check_output(
            [*k, "-n", "argocd", "get", "application.argoproj.io", app, "-o", "json"]
        )
    )
    spec, status = obj["spec"], obj["status"]
    require(
        spec["source"]["repoURL"] == repo
        and spec["source"]["targetRevision"] == "master"
        and spec["destination"]["server"] == "https://kubernetes.default.svc"
        and status["sync"]["revision"] == revision
        and not obj.get("operation"),
        f"Check {app} source, revision and pending operations.",
    )
    if restart:
        require(
            status["sync"]["status"] == "Synced" and status["health"]["status"] == "Healthy",
            f"Wait for {app} to be Synced and Healthy.",
        )
    return revision


def sync(k, context, app):
    revision = reviewed_app(k, app, restart=False)
    if app == "obiad":
        sealed.check(k, context, live=True)
        jobs = subprocess.check_output([*k, "-n", "obiad", "get", "jobs", "-o", "name"], text=True)
        require(
            not any(job.startswith("job.batch/obiad-setup-") for job in jobs.splitlines()),
            "A setup Job exists. Check its state and writes before retrying.",
        )
        pods = json.loads(
            subprocess.check_output(
                [
                    *k,
                    "-n",
                    "obiad",
                    "get",
                    "pods",
                    "-l",
                    "app.kubernetes.io/name=obiad-setup",
                    "-o",
                    "json",
                ]
            )
        )
        require(
            all(p["status"]["phase"] in ("Succeeded", "Failed") for p in pods["items"]),
            "An Obiad setup pod is still active.",
        )
    if app == "achtung":
        print("A replacement ends all rooms. Check that no match needs to continue.")
    confirm(context, f"Check prior writes. Sync {app} at {revision}?")
    subprocess.run(
        [
            "argocd",
            "app",
            "sync",
            app,
            "--core",
            "--kube-context",
            context,
            "--app-namespace",
            "argocd",
            "--revision",
            revision,
            "--timeout",
            "600",
        ],
        check=True,
    )


def restart(k, context, target):
    ns, deployment = target.split("/")
    revision = reviewed_app(k, ns, restart=True)
    if deployment == "changes-api":
        providers = json.loads(
            subprocess.check_output(
                [
                    *k,
                    "-n",
                    ns,
                    "get",
                    "sealedsecret",
                    "changes-providers",
                    "-o",
                    "json",
                ]
            )
        )
        status = providers.get("status", {})
        require(
            status.get("observedGeneration") == providers["metadata"]["generation"]
            and any(
                c["type"] == "Synced" and c["status"] == "True"
                for c in status.get("conditions", [])
            ),
            "Wait for the provider Secret to sync before restarting.",
        )
        print("Drain recording and deletion jobs. The single writer will stop briefly.")
    if ns == "achtung":
        print("A restart ends all rooms. Check that no match needs to continue.")
    confirm(context, f"Restart {target} at {revision}?")
    rollout = [*k, "-n", ns, "rollout"]
    subprocess.run([*rollout, "restart", f"deployment/{deployment}"], check=True)
    subprocess.run([*rollout, "status", f"deployment/{deployment}", "--timeout=300s"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", help="explicit kubeconfig context for cluster commands")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("routes", help="check public HTTPS routes and denials")
    commands.add_parser("metrics", help="check jobs through the Prometheus forward")
    commands.add_parser("status", help="show Git sync, workloads and claims")
    for service in PORTS:
        commands.add_parser(service, help=f"forward {service} to loopback in the foreground")
    commands.add_parser("sync", help="sync one child at master").add_argument("app", choices=APPS)
    commands.add_parser("restart", help="restart one app deployment").add_argument(
        "target", choices=DEPLOYMENTS
    )
    commands.add_parser("seal", help="replace ciphertext on a branch").add_argument(
        "target", choices=[*sealed.FILES, "all"]
    )
    commands.add_parser("check-secrets", help="validate ciphertext or live keys").add_argument(
        "--live", action="store_true"
    )
    commands.add_parser("secret-files", help="list managed SealedSecret paths")
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parents[1])
    if args.action == "routes":
        return routes()
    if args.action == "metrics":
        return metrics()
    if args.action == "secret-files":
        print(*sealed.FILES.values(), sep="\n")
        return
    if not args.context or args.context.startswith("-"):
        parser.error("set --context before the command")
    k = ["kubectl", f"--context={args.context}"]
    if args.action == "status":
        columns = "APP:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status,REVISION:.status.sync.revision"
        subprocess.run(
            [
                *k,
                "-n",
                "argocd",
                "get",
                "applications.argoproj.io",
                "-o",
                f"custom-columns={columns}",
            ],
            check=True,
        )
        subprocess.run([*k, "get", "deployments,statefulsets,jobs,pvc", "-A"], check=True)
        subprocess.run(
            [
                *k,
                "get",
                "pods",
                "-A",
                "--field-selector=status.phase!=Running,status.phase!=Succeeded",
            ],
            check=True,
        )
    elif args.action in PORTS:
        port = PORTS[args.action]
        print(
            f"Open http://127.0.0.1:{port} after forwarding starts. Press Ctrl+C to stop.",
            flush=True,
        )
        os.execvp(
            "kubectl",
            [
                *k,
                "-n",
                "observability",
                "port-forward",
                "--address",
                "127.0.0.1",
                f"svc/{args.action}",
                f"{port}:{port}",
            ],
        )
    elif args.action == "sync":
        sync(k, args.context, args.app)
    elif args.action == "restart":
        restart(k, args.context, args.target)
    elif args.action == "check-secrets":
        sealed.check(k, args.context, args.live)
    elif args.action == "seal":
        sealed.seal(k, args.context, args.target, confirm)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled.")
    except subprocess.CalledProcessError as error:
        sys.exit(f"{error.cmd[0]} failed (exit {error.returncode}).")
    except OSError as error:
        sys.exit(str(error))
