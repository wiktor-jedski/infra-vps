"""Release definitions shared by application CI and public infrastructure checks."""

import re
import sys
from pathlib import Path

INFRA = "wiktor-jedski/infra-vps"
PACKAGES = {
    "wiktor-jedski/homepage": ("homepage",),
    "wiktor-jedski/obiad": ("obiad-frontend", "obiad-backend", "obiad-setup"),
    "wiktor-jedski/changes": ("changes-frontend", "changes-backend"),
}
REPOS = {repo.split("/")[1]: repo for repo in PACKAGES}
IMAGE = re.compile(r"  - name: (\S+)\n    digest: (\S+)\n")
REGISTRY = "ghcr.io/wiktor-jedski/"
DIGEST = r"sha256:[0-9a-f]{64}"
PUSH = "Push: tests passed"
MANUAL = "Manual: tests bypassed"
COMPONENT_HEADER = "apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nimages:\n"


def require(condition, message):
    if not condition:
        sys.exit(message)


def image_path(app):
    return Path("apps", app, "images", "kustomization.yaml")


def validate_refs(packages, refs):
    require(len(refs) == len(packages), "Incomplete release")
    for package, ref in zip(packages, refs, strict=True):
        require(re.fullmatch(re.escape(REGISTRY + package) + "@" + DIGEST, ref),
                f"Expected a digest for {package}")


def read_component(path, packages):
    require(not path.is_symlink() and path.is_file(), f"{path}: expected an image file")
    text = path.read_text()
    require(text.startswith(COMPONENT_HEADER), f"{path}: invalid component header")
    offset = len(COMPONENT_HEADER)
    refs = []
    while offset < len(text):
        image = IMAGE.match(text, offset)
        require(image, f"{path}: invalid image entry")
        refs.append(f"{image[1]}@{image[2]}")
        offset = image.end()
    validate_refs(packages, refs)
    return refs


def read_components():
    components = {}
    for app, repo in REPOS.items():
        if Path("apps", app).exists():
            path = image_path(app)
            components[path] = read_component(path, PACKAGES[repo])
    for path in Path("apps").glob("*/images/**/*"):
        require(components.get(path), f"Unexpected image component file: {path}")
    return components


def release_mode(event, ref):
    if event == "pull_request":
        return None
    if event == "workflow_dispatch":
        return MANUAL if ref == "refs/heads/master" else None
    if event == "push" and ref == "refs/heads/master":
        return PUSH
    sys.exit("Unexpected build trigger")
