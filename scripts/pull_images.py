"""Pull pinned application images using the current Docker credentials."""

import subprocess

from release_spec import read_components, require


def pull_images(refs):
    for ref in refs:
        result = subprocess.run(["docker", "pull", "--platform", "linux/amd64", ref])
        require(result.returncode == 0, f"Failed to pull {ref}")


if __name__ == "__main__":
    components = read_components()
    require(components, "No application images found. Run from the infra-vps root.")
    for refs in components.values():
        pull_images(refs)
