"""Check safety properties of rendered resources, not a fixed inventory."""

import re
from pathlib import Path

import yaml

from scripts.charts import CHARTS
from scripts.release_spec import DIGEST, INFRA, PACKAGES, REGISTRY, image_path
from scripts.test.validate_release import REPOS, read_component

OPTIONS = "argocd.argoproj.io/sync-options"
ROOT = "argocd/applications"


def check_sync(app):
    spec = app["spec"]
    source = spec["source"]
    policy = spec["syncPolicy"]
    auto = policy["automated"]
    if (
        source["repoURL"] != f"https://github.com/{INFRA}.git"
        or source["targetRevision"] != "master"
        or spec["destination"]["server"] != "https://kubernetes.default.svc"
        or not all(auto.get(key) is True for key in ("enabled", "prune", "selfHeal"))
        or auto.get("allowEmpty") is not False
        or not 0 < policy["retry"]["limit"] <= 5
        or app["metadata"].get("finalizers")
    ):
        raise ValueError(f"{source['path']}: unsafe sync policy, source or destination")
    return source["path"], spec["destination"]["namespace"]


def check_deployment(targets):
    if check_sync(yaml.safe_load(Path("argocd/root.yaml").read_bytes())) != (
        ROOT,
        "argocd",
    ):
        raise ValueError("Wrong production root")
    if ROOT not in targets:
        raise ValueError(f"Missing production root: {ROOT}")
    has_claims = False
    retained = False
    sealed = set()
    watched = set()
    unsealers = set()
    for path, target in targets.items():
        refs = set()
        for doc in yaml.load_all(target.read_bytes(), Loader=yaml.CSafeLoader):
            if not doc:
                continue
            kind, meta = doc["kind"], doc["metadata"]
            name = meta["name"]
            spec = doc.get("spec", {})
            if kind == "SealedSecret":
                sealed.add(meta["namespace"])
            if path == "sealed-secrets":
                if kind == "Deployment" and name == "sealed-secrets":
                    args = spec["template"]["spec"]["containers"][0]["args"]
                    for flag, value in zip(args, args[1:]):
                        if flag == "--additional-namespaces":
                            watched.update(value.split(","))
                if kind == "RoleBinding" and doc["roleRef"]["name"] == "secrets-unsealer":
                    if any(
                        subject["kind"] == "ServiceAccount"
                        and subject["name"] == subject.get("namespace") == "sealed-secrets"
                        for subject in doc["subjects"]
                    ):
                        unsealers.add(meta["namespace"])
            if kind in {
                "Namespace",
                "PersistentVolumeClaim",
                "Application",
                "StorageClass",
            }:
                options = meta.get("annotations", {}).get(OPTIONS, "").split(",")
                if not {"Prune=confirm", "Delete=confirm"}.issubset(
                    options
                ) or meta.get("ownerReferences"):
                    raise ValueError(f"{path}: unprotected {kind} {name}")
            if kind == "Application":
                child, _ = check_sync(doc)
                if child not in targets:
                    raise ValueError(f"{name}: missing Application source {child}")
            elif kind == "StorageClass" and name == "local-path-retain":
                if (
                    doc.get("reclaimPolicy") != "Retain"
                    or doc["provisioner"] != "rancher.io/local-path"
                    or doc.get("volumeBindingMode") != "WaitForFirstConsumer"
                ):
                    raise ValueError(f"{path}: unsafe storage policy for {name}")
                retained = True
            elif kind == "PersistentVolumeClaim":
                if spec.get("storageClassName") != "local-path-retain":
                    raise ValueError(f"{path}: {name} has no retained storage")
                has_claims = True
            elif kind == "Service":
                public = path == "platform/caddy" and name == "caddy"
                if spec.get("type", "ClusterIP") != (
                    "LoadBalancer" if public else "ClusterIP"
                ) or spec.get("externalIPs"):
                    raise ValueError(f"{path}: unexpected exposure of {name}")
            elif kind in {"Ingress", "HTTPRoute", "Gateway"}:
                raise ValueError(f"{path}: unexpected public route {name}")
            if kind not in {"StatefulSet", "Deployment", "DaemonSet", "Job"}:
                continue
            pod = spec["template"]["spec"]
            if name == "postgres" and kind == "StatefulSet":
                if (
                    spec.get("persistentVolumeClaimRetentionPolicy")
                    != {"whenScaled": "Retain", "whenDeleted": "Retain"}
                    or spec.get("replicas") != 1
                    or spec.get("volumeClaimTemplates")
                ):
                    raise ValueError(f"{path}: unsafe database retention or replicas")
            for container in pod["containers"] + pod.get("initContainers", []):
                image = container["image"]
                if pod.get("hostNetwork") or any(
                    p.get("hostPort") for p in container.get("ports", [])
                ):
                    raise ValueError(f"{path}: unexpected host listener in {name}")
                if path not in CHARTS and not re.fullmatch(r"[^@]+@" + DIGEST, image):
                    raise ValueError(f"{path}: mutable image {image}")
                if image.startswith(REGISTRY):
                    refs.add(image)
        if path.startswith("apps/"):
            app = Path(path).name
            repo = REPOS.get(app)
            approved = (
                set(read_component(image_path(app), PACKAGES[repo])) if repo else set()
            )
            if refs != approved:
                raise ValueError(
                    f"{app}: rendered images differ from the approved release"
                )
    missing = sealed - (watched & unsealers)
    if missing:
        raise ValueError(f"Missing Sealed Secrets watch or role binding: {sorted(missing)}")
    if has_claims and not retained:
        raise ValueError("Claims require a retained local-path storage class")
    return "Verified sync, image, restore, storage and network policies for rendered resources"
