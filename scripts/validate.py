"""Validate a full checkout inside the infrastructure validator image."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

# CI baseline until the K3s version is selected. Helm and Kubeconform must agree.
KUBERNETES = "1.36.8"
SCHEMAS = "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/d1c4696e4196b30341bd6831f1eaead0585ce936"
KUSTOMIZATIONS = {"kustomization.yaml", "kustomization.yml", "Kustomization"}


def run(*args, **kwargs):
    print("+", *args, flush=True)
    subprocess.run(args, check=True, **kwargs)


def scan(directory):
    # Use the checks bundled with the pinned Trivy release.
    run("trivy", "config", "--skip-check-update", "--severity", "HIGH,CRITICAL",
        "--exit-code", "1", directory)


def render(directory):
    names = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    ).decode().split("\0")
    files = [Path(name) for name in names if name and Path(name).is_file()]
    charts = {p.parent for p in files if p.name == "Chart.yaml"}
    builds = {p.parent for p in files if p.name in KUSTOMIZATIONS}
    if charts & builds:
        sys.exit("Use separate directories for Helm charts and Kustomize builds")
    sources = [p for p in files if p.suffix in {".yaml", ".yml", ".json"} or p.name in KUSTOMIZATIONS]
    sources = [p for p in sources if not any(chart / "templates" in p.parents for chart in charts)]
    run("yamllint", "--strict", "--", *(p for p in sources if p.suffix != ".json"))

    # Patches and chart values are inputs, not standalone Kubernetes resources.
    raw = []
    for path in sources:
        for doc in yaml.safe_load_all(path.read_bytes()):
            if not isinstance(doc, dict):
                continue
            if doc.get("kind") == "Secret":
                sys.exit(f"{path}: plaintext Kubernetes Secret; seal it before committing")
            if any(parent in charts or parent in builds for parent in path.parents):
                continue
            if "kind" in doc or ("apiVersion" in doc and "metadata" in doc):
                raw.append(path)
                break

    for index, path in enumerate(sorted(charts | builds)):
        if path in charts:
            command = ["helm", "template", path.name, path, "--include-crds", "--kube-version", KUBERNETES]
        else:
            command = ["kustomize", "build", path]
        target = directory / f"{index}.yaml"
        with target.open("wb") as output:
            run(*command, stdout=output)
        if not any(doc is not None for doc in yaml.safe_load_all(target.read_bytes())):
            sys.exit(f"{path}: rendered no resources")
    return raw


def main():
    run("gitleaks", "git", "--redact", "--ignore-gitleaks-allow", "--log-opts=--full-history -m HEAD")
    run("gitleaks", "dir", "--redact", "--ignore-gitleaks-allow", ".")
    run("actionlint")
    with TemporaryDirectory() as tmp:
        rendered = Path(tmp)
        resources = render(rendered) + sorted(rendered.glob("*.yaml"))
        if resources:
            run("kubeconform", "-strict", "-summary", "-reject", "Secret",
                "-kubernetes-version", KUBERNETES, "-schema-location", SCHEMAS,
                "-schema-location", "schemas/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json",
                *resources)
        else:
            print("No Kubernetes manifests, Kustomize builds or Helm charts to validate.")
        scan(".")
        if any(rendered.iterdir()):
            scan(rendered)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
