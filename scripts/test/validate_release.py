"""Check image components and bot PR records using only the public checkout."""

import json
import os
import re
import subprocess
from pathlib import Path

from scripts.release_spec import INFRA, MANUAL, PUSH, REPOS, image_path, read_components, require

BOT = "jedski-vps-releases[bot]"


def check_record(body, app, run, attempt, refs):
    fields = body.replace("\r\n", "\n").strip().split("\n\n")
    start = 4 if app == "obiad" else 3
    require(len(fields) == start + len(refs), "Incomplete release record")
    link = f"https://github.com/{REPOS[app]}/actions/runs/{run}/attempts/{attempt}"
    require(fields[0] == f"[{app} source run]({link})", "Source run differs from release branch")
    require(re.fullmatch(r"Source: `[0-9a-f]{40}`", fields[1]), "Invalid release source")
    require(fields[2] in (f"**{PUSH}**", f"**{MANUAL}**"), "Invalid release mode")
    if app == "obiad":
        require(re.fullmatch(r"Catalog: `[0-9a-f]{40}`", fields[3]), "Invalid catalog pin")
    require(fields[start:] == [f"`{ref}`" for ref in refs],
            "Image list differs from the complete release record")


def check_pr(pr, changed, components):
    if pr["user"]["login"] != BOT:
        require(changed.isdisjoint(components), "Image updates require a release bot PR")
        return
    require(pr["head"]["repo"]["full_name"] == INFRA, "Unexpected release repository")
    match = re.fullmatch(r"releases/([a-z]+)/([1-9][0-9]*)-([1-9][0-9]*)", pr["head"]["ref"])
    require(match and match[1] in REPOS, "Invalid release branch")
    app, run, attempt = match.groups()
    path = image_path(app)
    require(changed == {path} and components.get(path), "A release must change only its own image list")
    check_record(pr["body"] or "", app, run, attempt, components[path])


def main():
    components = read_components()
    if os.getenv("GITHUB_EVENT_NAME") == "pull_request":
        pr = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["pull_request"]
        diff = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z",
                                        pr["base"]["sha"] + "..." + pr["head"]["sha"]])
        changed = {Path(name) for name in os.fsdecode(diff).split("\0") if name}
        check_pr(pr, changed, components)


if __name__ == "__main__":
    main()
