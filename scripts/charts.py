"""Fetch the same verified Helm archives for bootstrap and validation."""

import hashlib
import json
import sys
from pathlib import Path
from urllib.request import urlopen

CHARTS = json.loads(Path("bootstrap/charts.json").read_text())


def fetch(name, directory):
    chart = CHARTS[name]
    with urlopen(chart["url"], timeout=30) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != chart["sha256"]:
        raise ValueError(f"{name}: chart checksum mismatch")
    path = directory / f"{name}.tgz"
    path.write_bytes(data)
    return path


if __name__ == "__main__":
    for name in CHARTS:
        print(fetch(name, Path(sys.argv[1])))
