"""Check the resources selected by production, not patches or image lists alone."""

import re
from pathlib import Path

import yaml

from scripts.release_spec import DIGEST, INFRA, PACKAGES, REGISTRY, image_path
from scripts.test.validate_release import REPOS, read_component

OPTIONS = "argocd.argoproj.io/sync-options"
ROOT = "argocd/applications"
CHILDREN = {"apps/homepage": "homepage", "apps/obiad": "obiad", "apps/changes": "changes",
            "platform/caddy": "edge", "platform/observability": "observability"}


def check_sync(app):
    spec = app["spec"]
    source = spec["source"]
    policy = spec["syncPolicy"]
    auto = policy["automated"]
    if (source["repoURL"] != f"https://github.com/{INFRA}.git" or source["targetRevision"] != "master"
            or spec["destination"]["server"] != "https://kubernetes.default.svc"
            or not all(auto.get(key) is True for key in ("enabled", "prune", "selfHeal"))
            or auto.get("allowEmpty") is not False or not 0 < policy["retry"]["limit"] <= 5
            or app["metadata"].get("finalizers")):
        raise ValueError(f"{source['path']}: unsafe sync policy, source or destination")
    return source["path"], spec["destination"]["namespace"]


def check_deployment(targets):
    if check_sync(yaml.safe_load(Path("argocd/root.yaml").read_bytes())) != (ROOT, "argocd"):
        raise ValueError("Wrong production root")
    children = {}
    namespaces = set()
    claims = set()
    databases = set()
    held = set()
    retained = False
    for path in [ROOT, *CHILDREN, "argocd", "sealed-secrets"]:
        refs = set()
        for doc in yaml.load_all(targets[path].read_bytes(), Loader=yaml.CSafeLoader):
            if not doc:
                continue
            kind, meta = doc["kind"], doc["metadata"]
            name = meta["name"]
            spec = doc.get("spec", {})
            if kind in {"Namespace", "PersistentVolumeClaim", "Application", "StorageClass"}:
                options = meta.get("annotations", {}).get(OPTIONS, "").split(",")
                if not {"Prune=confirm", "Delete=confirm"}.issubset(options) or meta.get("ownerReferences"):
                    raise ValueError(f"{path}: unprotected {kind} {name}")
            if kind == "Application":
                child, namespace = check_sync(doc)
                children[child] = namespace
            elif kind == "Namespace":
                namespaces.add(name)
            elif kind == "StorageClass" and name == "local-path-retain":
                retained = (doc["reclaimPolicy"] == "Retain" and doc["provisioner"] == "rancher.io/local-path"
                            and doc["volumeBindingMode"] == "WaitForFirstConsumer")
            elif kind == "PersistentVolumeClaim":
                if spec.get("storageClassName") != "local-path-retain":
                    raise ValueError(f"{path}: {name} has no retained storage")
                claims.add((meta["namespace"], name))
            elif kind == "Service":
                public = path == "platform/caddy" and name == "caddy"
                if spec.get("type", "ClusterIP") != ("LoadBalancer" if public else "ClusterIP") or spec.get("externalIPs"):
                    raise ValueError(f"{path}: unexpected exposure of {name}")
            elif kind in {"Ingress", "HTTPRoute", "Gateway"}:
                raise ValueError(f"{path}: unexpected public route {name}")
            if kind not in {"StatefulSet", "Deployment", "DaemonSet", "Job"}:
                continue
            pod = spec["template"]["spec"]
            if name == "postgres" and kind == "StatefulSet":
                if (spec.get("persistentVolumeClaimRetentionPolicy") != {"whenScaled": "Retain", "whenDeleted": "Retain"}
                        or spec.get("replicas") != 1 or spec.get("volumeClaimTemplates")):
                    raise ValueError(f"{path}: unsafe database retention or replicas")
                databases.add(meta["namespace"])
            if path == "apps/changes" and name != "postgres":
                if kind != "Deployment" or spec.get("replicas") != 0:
                    raise ValueError(f"Restore hold violated by {name}")
                held.add(name)
            for container in pod["containers"] + pod.get("initContainers", []):
                image = container["image"]
                if pod.get("hostNetwork") or any(p.get("hostPort") for p in container.get("ports", [])):
                    raise ValueError(f"{path}: unexpected host listener in {name}")
                if path in CHILDREN and not re.fullmatch(r"[^@]+@" + DIGEST, image):
                    raise ValueError(f"{path}: mutable image {image}")
                if image.startswith(REGISTRY):
                    refs.add(image)
        if path.startswith("apps/"):
            app = Path(path).name
            if refs != set(read_component(image_path(app), PACKAGES[REPOS[app]])):
                raise ValueError(f"{app}: rendered images differ from the approved release")
    if children != CHILDREN or namespaces != set(CHILDREN.values()):
        raise ValueError("Production children or namespaces differ from the release")
    if held != {"changes-api", "changes-web"} or databases != {"obiad", "changes"}:
        raise ValueError("Missing restore hold or database")
    if not retained or claims != {("obiad", "postgres"), ("changes", "postgres"), ("changes", "audio"),
                                  ("edge", "caddy-acme"), ("observability", "prometheus")}:
        raise ValueError(f"Check retention and claim inventory: {sorted(claims)}")
    return "Production root, digests, restore hold, retained storage and private services verified"
