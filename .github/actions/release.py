"""Scan local images, publish one release, or verify it on a fresh runner."""

import json
import os
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PACKAGES = {
    "wiktor-jedski/homepage": ("homepage",),
    "wiktor-jedski/obiad": ("obiad-frontend", "obiad-backend", "obiad-setup"),
    "wiktor-jedski/changes": ("changes-frontend", "changes-backend"),
}
REGISTRY = "ghcr.io/wiktor-jedski/"
DIGEST = r"sha256:[0-9a-f]{64}"


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def scan_report(package, report):
    # Never print secret matches, file names or snippets in a public log.
    secrets = fixed = 0
    for result in report["Results"]:
        secrets += len(result.get("Secrets", []))
        for finding in result.get("Vulnerabilities", []):
            if finding["Severity"] not in ("HIGH", "CRITICAL"):
                continue
            version = finding.get("FixedVersion")
            fixed += bool(version)
            print(package, finding["VulnerabilityID"], finding["Severity"],
                  f"fix: {version}" if version else "unfixed")
    print(f"{package}: {secrets} secrets, {fixed} fixable HIGH/CRITICAL findings")
    return not (secrets or fixed)


def scan(packages):
    images = {}
    passed = True
    for package in packages:
        # Resolve once. Publish the exact image that passed the scanner.
        image = output("docker", "image", "inspect", "--format", "{{.Id}}", f"{package}:local")
        images[package] = image
        report = output("./trivy", "image", "--quiet", "--image-src=docker",
                        "--scanners=vuln,secret", "--image-config-scanners=secret",
                        "--ignorefile=", "--secret-config=", "--config=",
                        "--format=json", "--list-all-pkgs=false", image)
        passed &= scan_report(package, json.loads(report))
    if not passed:
        sys.exit("Release blocked by Trivy")
    return images


def check_private(package, token, *, allow_new=False):
    request = Request(f"https://api.github.com/users/wiktor-jedski/packages/container/{package}",
                      headers={"Authorization": f"Bearer {token}"})
    try:
        with urlopen(request, timeout=30) as response:
            visibility = json.load(response)["visibility"]
    except HTTPError as error:
        # GHCR creates new packages as private. Check again in the pull job.
        if allow_new and error.code == 404:
            return
        raise
    if visibility != "private":
        sys.exit(f"Not a private package: {package}")


def validate_refs(packages, refs):
    for package, ref in zip(packages, refs, strict=True):
        if not re.fullmatch(re.escape(REGISTRY + package) + "@" + DIGEST, ref):
            sys.exit(f"Expected a digest for {package}")


def publish(images, source, mode, revision):
    refs = []
    for package, image in images.items():
        name = REGISTRY + package
        tag = f"{name}:{source}-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
        subprocess.run(["docker", "tag", image, tag], check=True)
        log = output("docker", "push", "--platform", "linux/amd64", tag)
        digest = re.search(rf"\bdigest: ({DIGEST})\b", log)
        if not digest:
            sys.exit(f"No registry digest for {package}")
        refs.append(f"{name}@{digest[1]}")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(f"### Release `{source}`", mode, sep="\n\n", file=summary)
        if revision:
            print(f"\nCatalog: `{revision}`", file=summary)
        for ref in refs:
            print(f"\n`{ref}`", file=summary)
    with open(os.environ["GITHUB_OUTPUT"], "a") as outputs:
        print("refs=" + " ".join(refs), file=outputs)


def release_mode(event, ref):
    if event == "workflow_dispatch":
        return "Manual: tests bypassed" if ref == "refs/heads/master" else None
    if event == "push" and ref == "refs/heads/master":
        return "Push: tests passed"
    sys.exit("Unexpected build trigger")


def main(command):
    env = os.environ
    token = env.pop("PACKAGE_TOKEN", "")
    repo = env["GITHUB_REPOSITORY"]
    packages = PACKAGES[repo]
    mode = release_mode(env["GITHUB_EVENT_NAME"], env["GITHUB_REF"])
    if bool(token) != bool(mode):
        sys.exit("Only master releases require package credentials")
    if command == "images":
        revision = env["DATA_REVISION"]
        if mode and repo == "wiktor-jedski/obiad":
            if not re.fullmatch("[0-9a-f]{40}", revision):
                sys.exit("Missing Obiad data revision")
        elif revision:
            sys.exit("Unexpected private data revision")
        images = scan(packages)
        if not mode:
            return
    elif command == "pull" and mode:
        refs = env["RELEASE_REFS"].split()
        validate_refs(packages, refs)
    else:
        sys.exit("Unexpected operation")
    for package in packages:
        check_private(package, token, allow_new=command == "images")
    with TemporaryDirectory() as config:
        env["DOCKER_CONFIG"] = config
        subprocess.run(["docker", "login", "ghcr.io", "-u", env["GITHUB_ACTOR"], "--password-stdin"],
                       input=token, text=True, check=True)
        if command == "images":
            publish(images, env["GITHUB_SHA"], mode, revision)
        else:
            for ref in refs:
                subprocess.run(["docker", "pull", "--platform", "linux/amd64", ref], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
