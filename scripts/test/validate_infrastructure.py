"""Validate a full checkout inside the infrastructure validator image."""

import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import yaml

from scripts.charts import CHARTS, fetch
from scripts.test.validate_deployment import check_deployment

KUBERNETES = Path("bootstrap/k3s/version").read_text().strip().removeprefix("v").split("+")[0]
SCHEMAS = "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/d1c4696e4196b30341bd6831f1eaead0585ce936"
KUSTOMIZATIONS = {"kustomization.yaml", "kustomization.yml", "Kustomization"}


def run(*command, output=None):
    result = subprocess.run(
        command, check=True, stdout=output or subprocess.PIPE,
        stderr=subprocess.PIPE if output else subprocess.STDOUT,
        text=True, errors="replace",
    )
    return result.stderr if output else result.stdout


def scan(path, *options):
    # Use the checks bundled with the pinned Trivy release.
    return run("trivy", "config", "--skip-check-update", "--severity", "HIGH,CRITICAL",
               "--exit-code", "1", *options, path)


def discover():
    names = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    ).decode().split("\0")
    files = [Path(name) for name in names if name and Path(name).is_file()]
    charts = {p.parent for p in files if p.name == "Chart.yaml"}
    builds = {p.parent for p in files if p.name in KUSTOMIZATIONS}
    sources = [p for p in files if p.suffix in {".yaml", ".yml", ".json"} or p.name in KUSTOMIZATIONS]
    sources = [p for p in sources if not any(chart / "templates" in p.parents for chart in charts)]
    return sources, charts, builds


def inspect_sources(sources, charts, builds):
    # Patches and chart values are inputs, not standalone Kubernetes resources.
    raw = []
    errors = [f"{p}: separate Helm charts and Kustomize builds" for p in sorted(charts & builds)]
    for path in sources:
        try:
            standalone = not any(parent in charts or parent in builds for parent in path.parents)
            resource = False
            for doc in yaml.safe_load_all(path.read_bytes()):
                if not isinstance(doc, dict):
                    continue
                if doc.get("kind") == "Secret":
                    errors.append(f"{path}: plaintext Kubernetes Secret; seal it before committing")
                if "kind" in doc or ("apiVersion" in doc and "metadata" in doc):
                    resource = True
            if standalone and resource:
                raw.append(path)
        except (OSError, yaml.YAMLError) as error:
            errors.append(f"{path}: {error}")
    return raw, errors


def render(path, chart, target):
    if path in CHARTS:
        archive = fetch(path, target.parent.parent)
        command = ["helm", "template", path, archive, "--namespace", path, "--include-crds",
                   "--kube-version", KUBERNETES, "-f", f"bootstrap/{path}/values.yaml"]
        if path == "argocd":
            command.extend(["--set-file", "vpsSyncTemplate=bootstrap/argocd/vps-sync.tpl"])
    elif chart:
        command = ["helm", "template", path.name, path, "--include-crds", "--kube-version", KUBERNETES]
    else:
        command = ["kustomize", "build", path]
    # Publish only complete output to the directory that Trivy scans.
    staging = target.parent.parent / target.name
    with staging.open("wb") as output:
        log = run(*command, output=output)
    found = False
    for doc in yaml.load_all(staging.read_bytes(), Loader=yaml.CSafeLoader):
        if doc is None:
            continue
        found = True
        if doc["kind"] == "Secret":
            # Argo initializes its empty Helm-owned Secret on first startup.
            if (path != "argocd" or doc["metadata"]["name"] != "argocd-secret"
                    or doc.get("data") or doc.get("stringData")):
                raise ValueError(f"{path}: rendered a plaintext Secret")
        if path in CHARTS and doc["kind"] == "CustomResourceDefinition":
            spec = doc["spec"]
            directory = staging.parent / "schemas" / spec["group"]
            directory.mkdir(parents=True, exist_ok=True)
            for version in spec["versions"]:
                filename = f'{spec["names"]["kind"].lower()}_{version["name"]}.json'
                (directory / filename).write_text(json.dumps(version["schema"]["openAPIV3Schema"]))
    if not found:
        raise ValueError(f"{path}: rendered no resources")
    staging.rename(target)
    return log


def crd_schema(directory):
    # The strict Kubernetes schema catalog omits the recursive CRD schema.
    url = (f"https://raw.githubusercontent.com/kubernetes/kubernetes/v{KUBERNETES}/"
           "api/openapi-spec/v3/apis__apiextensions.k8s.io__v1_openapi.json")
    with urlopen(url, timeout=30) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != "1c7dd621bece6661867bcc29471f774a46b36c02567d59815c7c72f6d08aa512":
        raise ValueError("Check the Kubernetes CRD schema against the K3s pin")
    group = directory / "schemas/apiextensions.k8s.io"
    group.mkdir(parents=True, exist_ok=True)
    schema = {"components": json.loads(data)["components"],
              "$ref": "#/components/schemas/io.k8s.apiextensions-apiserver.pkg.apis.apiextensions.v1.CustomResourceDefinition"}
    (group / "customresourcedefinition_v1.json").write_text(json.dumps(schema))
    return ""


def report(name, log, failed):
    status = "FAIL" if failed else "PASS"
    title = f"{status}: {name}"
    if os.getenv("GITHUB_ACTIONS"):
        print(f"::group::{title}\n{log.rstrip()}\n::endgroup::", flush=True)
    else:
        print(title, log.rstrip(), sep="\n", flush=True)


def collect(jobs):
    failures = []
    for future in as_completed(jobs):
        name = jobs[future]
        try:
            log = future.result()
        except subprocess.CalledProcessError as error:
            log = f"{error.stdout or error.stderr or ''}\nExit code: {error.returncode}"
        except (KeyError, OSError, ValueError, yaml.YAMLError) as error:
            log = str(error)
        else:
            report(name, log, False)
            continue
        failures.append(name)
        report(name, log, True)
    return failures


def main():
    sources, charts, builds = discover()
    workers = min(4, os.process_cpu_count() or 2)
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=workers) as pool:
        rendered = Path(tmp) / "rendered"
        rendered.mkdir()
        controller = Path(tmp) / "controller"
        controller.mkdir()
        jobs = {
            pool.submit(scan, "."): "Trivy (sources)",
            pool.submit(run, sys.executable, "-m", "scripts.test.validate_release"): "Release images",
            pool.submit(run, "gitleaks", "git", "--redact", "--ignore-gitleaks-allow",
                        "--log-opts=--full-history -m HEAD"): "Gitleaks (history)",
        }
        renders = {pool.submit(crd_schema, Path(tmp)): "Kubernetes CRD schema"}
        targets = {}
        for name in CHARTS:
            target = (controller if name == "argocd" else rendered) / f"{name}.yaml"
            targets[name] = target
            renders[pool.submit(render, name, True, target)] = f"Helm: {name}"
        # Source checks report conflicts; neither renderer owns those paths.
        for index, path in enumerate(sorted(charts ^ builds)):
            chart = path in charts
            # Components are inputs to their parent, not standalone builds.
            if not chart and (path.match("apps/*/images") or path.parent == Path("components")):
                continue
            name = "Helm" if chart else "Kustomize"
            target = rendered / f"{index}.yaml"
            targets[str(path)] = target
            future = pool.submit(render, path, chart, target)
            renders[future] = f"{name}: {path} -> {index}.yaml"

        jobs[pool.submit(run, "gitleaks", "dir", "--redact", "--ignore-gitleaks-allow", ".")] = "Gitleaks (files)"
        jobs[pool.submit(run, "actionlint")] = "actionlint"
        yaml_files = [p for p in sources if p.suffix != ".json"]
        if yaml_files:
            jobs[pool.submit(run, "yamllint", "--strict", "--", *yaml_files)] = "yamllint"

        raw, errors = inspect_sources(sources, charts, builds)
        report("Source checks", "\n".join(errors), bool(errors))
        failures = ["Source checks"] if errors else []
        render_failures = collect(renders)
        failures.extend(render_failures)
        if not render_failures:
            jobs[pool.submit(check_deployment, targets)] = "Deployment guards"
        outputs = sorted(rendered.glob("*.yaml"))
        if outputs:
            jobs[pool.submit(scan, rendered)] = "Trivy (rendered)"
        conform = [
            "kubeconform", "-strict", "-summary", "-kubernetes-version", KUBERNETES,
            "-schema-location", tmp + "/schemas/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json",
            "-schema-location", SCHEMAS,
        ]
        if targets["argocd"].exists():
            jobs[pool.submit(scan, controller, "--ignore-policy", "scripts/test/argocd.rego")] = "Trivy (Argo CD)"
            jobs[pool.submit(run, *conform, targets["argocd"])] = "Kubeconform (Argo CD)"
        if raw or outputs:
            jobs[pool.submit(run, *conform, "-reject", "Secret", *raw, *outputs)] = "Kubeconform"
        failures.extend(collect(jobs))
    if failures:
        sys.exit("Failed checks: " + ", ".join(sorted(failures)))


if __name__ == "__main__":
    main()
