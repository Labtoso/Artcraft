"""Plan full builds and append-only repairs of already published releases."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys

RUNNERS = {"windows": "windows-latest", "linux": "ubuntu-22.04", "macos": "macos-15"}


def asset_platform(name):
    match = re.search(r"-(windows|linux|macos)-", name)
    return match[1] if match else None


def build_plan(entry, existing, rev, force=False):
    same = bool(existing) and all(existing.get(key) == value for key, value in {
        "upstream_tag": entry["tag"], "version": entry["version"], "debrand_rev": rev
    }.items())
    if same and not force:
        present = {asset_platform(asset["name"]) for asset in existing["assets"]}
        missing = [os for os in RUNNERS if os not in present]
        return missing, True
    return list(RUNNERS), False


def matrix_for_prepared(wanted, patches):
    jobs = []
    for app in wanted:
        if not (patches / f'patch-{app["id"]}' / f'{app["id"]}.patch').is_file():
            continue
        jobs.extend({"app": app, "os": {"name": os, "runner": RUNNERS[os]}} for os in app["platforms"])
    return {"include": jobs}


if __name__ == "__main__":
    matrix = matrix_for_prepared(json.loads(sys.argv[1]), Path(sys.argv[2]))
    print(f"matrix={json.dumps(matrix)}")
    print(f"any={'true' if matrix['include'] else 'false'}")
