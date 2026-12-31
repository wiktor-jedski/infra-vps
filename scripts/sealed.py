"""Manage only the reviewed SealedSecret destinations. Never log plaintext."""

import base64
import getpass
import json
import os
import subprocess
import warnings
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.release_spec import INFRA, require

FIELDS = {
    "postgres": ("POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD"),
    "changes-db": ("PGPASSWORD",),
    "changes-providers": ("OPENAI_API_KEY", "GEMINI_API_KEY"),
    "obiad-owner": ("OBIAD_OWNER_PASSWORD",),
    "obiad-runtime": ("OBIAD_RUNTIME_PASSWORD",),
    "grafana": ("admin-password", "secret-key"),
    "ghcr": (".dockerconfigjson",),
}
FILES = {
    f"{ns}/{name}": Path("apps", ns, f"{name}.sealed.json")
    for ns, names in {
        "changes": ("postgres", "changes-db", "changes-providers", "ghcr"),
        "obiad": ("postgres", "obiad-owner", "obiad-runtime", "ghcr"),
        "homepage": ("ghcr",),
        "achtung": ("ghcr",),
    }.items()
    for name in names
}
FILES["observability/grafana"] = Path("platform/observability/grafana.sealed.json")
CONSTANTS = {"POSTGRES_USER": "postgres", "POSTGRES_DB": "postgres"}


def encode(value):
    return base64.b64encode(value.encode()).decode("ascii")


def secret_type(name):
    return "kubernetes.io/dockerconfigjson" if name == "ghcr" else "Opaque"


def controller(context, *args, data=None):
    return subprocess.check_output(
        [
            "kubeseal",
            f"--context={context}",
            "--controller-name=sealed-secrets",
            "--controller-namespace=sealed-secrets",
            *args,
        ],
        input=data,
        stderr=subprocess.DEVNULL,
    )


def validate(target, obj, live=False):
    ns, name = target.split("/")
    address = {"namespace": ns, "name": name}
    if live:
        require(
            obj["kind"] == "Secret"
            and obj["apiVersion"] == "v1"
            and address.items() <= obj["metadata"].items(),
            f"Wrong live Secret: {target}",
        )
        data, template = obj["data"], obj
        if name == "postgres":
            require(
                all(data.get(key) == encode(value) for key, value in CONSTANTS.items()),
                f"{target}: POSTGRES_USER and POSTGRES_DB must both be postgres",
            )
    else:
        spec = obj["spec"]
        template, data = spec["template"], spec["encryptedData"]
        require(
            obj["kind"] == "SealedSecret"
            and obj["apiVersion"] == "bitnami.com/v1alpha1"
            and obj["metadata"] == template["metadata"] == address
            and all(
                "data" not in part and "stringData" not in part for part in (obj, spec, template)
            ),
            f"Expected a strict, ciphertext-only SealedSecret: {target}",
        )
    require(
        template.get("type", "Opaque") == secret_type(name)
        and set(data) == set(FIELDS[name])
        and all(isinstance(value, str) and value for value in data.values()),
        f"Check Secret type and keys for {target}",
    )


def check_render(k, paths):
    import yaml

    for directory in sorted({path.parent for path in paths}):
        rendered = subprocess.check_output([*k, "kustomize", str(directory)])
        docs = list(yaml.safe_load_all(rendered))
        for path in paths:
            if path.parent == directory:
                require(
                    docs.count(json.loads(path.read_bytes())) == 1,
                    f"Expected exactly one unchanged resource for {path}",
                )


def check(k, context, live=False):
    for target, path in FILES.items():
        if live:
            ns, name = target.split("/")
            raw = subprocess.check_output([*k, "-n", ns, "get", "secret", name, "-o", "json"])
            validate(target, json.loads(raw), live=True)
        else:
            raw = path.read_bytes()
            validate(target, json.loads(raw))
            controller(context, "--validate", data=raw)
        print(f"OK: {target}")
    if not live:
        check_render(k, FILES.values())


def read_secret(target, shared):
    ns, name = target.split("/")
    values = {}
    for key in FIELDS[name]:
        value = CONSTANTS.get(key) or shared.get(key)
        if value is None:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass(f"{target} / {key}: ")
            require(value, f"Empty value for {target} / {key}")
            if name == "ghcr":
                auth = encode(f"{INFRA.split('/')[0]}:{value}")
                value = json.dumps({"auths": {"ghcr.io": {"auth": auth}}})
                shared[key] = value
            elif key == "POSTGRES_PASSWORD":
                require(
                    value != shared.get("previous_admin"),
                    "Use different PostgreSQL admin passwords.",
                )
                shared["previous_admin"] = value
        values[key] = encode(value)
    if name == "changes-providers":
        require(
            values["OPENAI_API_KEY"] != values["GEMINI_API_KEY"], "Use two distinct provider keys."
        )
    return json.dumps(
        {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"namespace": ns, "name": name},
            "type": secret_type(name),
            "data": values,
        }
    ).encode()


def seal(k, context, selection, confirm):
    branch = subprocess.check_output(["git", "branch", "--show-current"], text=True).strip()
    require(
        branch
        and branch not in ("master", "main")
        and subprocess.run(
            ["git", "merge-base", "--is-ancestor", "origin/master", "HEAD"], check=False
        ).returncode
        == 0,
        "Use a reviewed feature branch based on origin/master.",
    )
    selected = FILES if selection == "all" else {selection: FILES[selection]}
    require(
        not subprocess.check_output(["git", "status", "--porcelain", "--", *selected.values()]),
        "Commit or set aside edits to the selected ciphertext first.",
    )
    confirm(
        context, f"Replace {selection} ciphertext on {branch}? This does not apply credentials."
    )
    with TemporaryDirectory(prefix=".seal.", dir=".") as stage:
        cert = Path(stage, "cert.pem")
        cert.write_bytes(controller(context, "--fetch-cert"))
        shared = {}
        staged = {}
        for index, (target, path) in enumerate(selected.items()):
            require(
                not path.is_symlink() and path.resolve() == Path.cwd() / path,
                f"Refusing a symlink: {path}",
            )
            raw = controller(
                context,
                "--cert",
                str(cert),
                "--scope",
                "strict",
                "--format",
                "json",
                data=read_secret(target, shared),
            )
            validate(target, json.loads(raw))
            controller(context, "--validate", data=raw)
            new, old = Path(stage, f"{index}.new"), Path(stage, f"{index}.old")
            new.write_bytes(raw)
            if path.exists():
                os.link(path, old)
            staged[path] = (new, old)
        # Publish only after controller validation. Restore the batch on render failure.
        with ExitStack() as rollback:
            for path, (new, old) in staged.items():
                if old.exists():
                    rollback.callback(old.replace, path)
                else:
                    rollback.callback(path.unlink, missing_ok=True)
                new.replace(path)
            check_render(k, selected.values())
            rollback.pop_all()
    print("Review ciphertext and run check-secrets before opening a PR.")
