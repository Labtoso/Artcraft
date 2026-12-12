#!/usr/bin/env python3
"""Publish freshly built apps: one release per app version plus the big suite release.

Reads build/discovered.json and dist/<app>/* (the files the build jobs produced). For every app
with files:
  * release `<app>-v<version>` holds that version's files and SHA256SUMS,
  * release `suite` (always "Latest") swaps that app's old files for the new ones,
  * state/versions.json records what is published (the launcher feed and the website read it).
Apps without files (their build failed) keep their previous version everywhere.

Writes build/failed.txt with the apps that should have been built but weren't.
Needs GH_TOKEN and GITHUB_REPOSITORY; uses the gh CLI.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import re
import subprocess
import sys

from platforms import asset_platform, build_plan

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE = os.path.join(ROOT, "state", "versions.json")
REPO = os.environ.get("GITHUB_REPOSITORY", "Labtoso/Artcraft")
SUITE_TAG = "suite"


def gh(*args, check=True, capture=False):
    print("+ gh", " ".join(args), flush=True)
    return subprocess.run(["gh", *args], check=check, text=True, capture_output=capture)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


VERSION_NOTES = (
    "Download files of every app at version {version}, for the ArtCraft Launcher's update check. "
    f"Each app has its own release with notes (for example `photocraft-v{{version}}`), "
    f"and the [suite release](https://github.com/{REPO}/releases/tag/{SUITE_TAG}) holds all current apps."
)


def release_exists(tag: str) -> bool:
    return gh("release", "view", tag, "--repo", REPO, "--json", "tagName", check=False, capture=True).returncode == 0


def clean_notes(text: str) -> str:
    """The original notes without community lines."""
    lines = [l for l in text.strip().splitlines() if not re.search(r"discord|bsky|bluesky|linkedin|instagram|tiktok|x\.com/", l, re.I)]
    return "\n".join(lines)


def app_notes(app: dict, upstream_url: str) -> str:
    return (
        f"## Added\n"
        f"- {app['name']} {app['version']}, built from the original release "
        f"[{app['tag']}]({upstream_url}) without community links (Discord, social networks).\n\n"
        f"## Fixed\n"
        f"- Everything the original {app['tag']} fixed, see its release notes below.\n\n"
        f"## Install\n"
        f"- Easiest: install the **ArtCraft Launcher** from the [suite release](https://github.com/{REPO}/releases/tag/{SUITE_TAG}); it installs and updates every app.\n"
        f"- Or download the file for your system below: `windows-x64.msi` (installer) or `windows-x64.zip` (portable) for Windows, "
        f"`.AppImage`, `.deb`, `.rpm` or `.tar.gz` for Linux, `macos-universal.dmg` for macOS (Apple silicon and Intel). Checksums are in `SHA256SUMS`.\n"
        f"- macOS: the apps are not notarized by Apple. After the first start, open *System Settings → Privacy & Security* and click *Open Anyway* (or run `xattr -dr com.apple.quarantine /Applications/<App>.app`).\n\n"
        f"---\n\n### Original release notes\n\n{clean_notes(app.get('upstream_notes', ''))}\n"
    )


def suite_notes(state: dict) -> str:
    rows = []
    for app_id, s in sorted(state.items(), key=lambda kv: (kv[0] != "artcraft-launcher", kv[0])):
        rows.append(f"| {s['name']} | {s['version']} | [{s['upstream_tag']}](https://github.com/storytold/{s['repo']}/releases/tag/{s['upstream_tag']}) | [{app_id}-v{s['version']}](https://github.com/{REPO}/releases/tag/{app_id}-v{s['version']}) |")
    return (
        "## Added\n"
        "- The current version of every Craft app in one place, without community links.\n\n"
        "## Fixed\n"
        "- Updated automatically whenever an app gets a new version or a new app comes out.\n\n"
        "## Install\n"
        "- **Recommended:** download `artcraft-launcher-…-windows-x64.msi` (Windows), `artcraft-launcher-…-linux-x86_64.AppImage` (Linux) or `artcraft-launcher-…-macos-universal.dmg` (macOS), "
        "start it and install any app with one click. It keeps everything up to date by itself.\n"
        "- Or pick a single app's file below. Checksums are in `SHA256SUMS`.\n"
        "- macOS: the apps are not notarized by Apple. After the first start, open *System Settings → Privacy & Security* and click *Open Anyway* (or run `xattr -dr com.apple.quarantine /Applications/<App>.app`).\n\n"
        "| App | Version | Original | Single release |\n|---|---|---|---|\n" + "\n".join(rows) + "\n"
    )


def publishable(item, existing, rev, files):
    """A full build needs Windows/Linux; a repair may only add still missing platforms."""
    incoming = {asset_platform(os.path.basename(f)) for f in files}
    if not files or None in incoming or not incoming <= set(item["platforms"]):
        return False
    if item["debrand_rev"] != rev:
        return False
    if not item["repair"]:
        return {"windows", "linux"} <= incoming
    missing, same = build_plan(item, existing, rev)
    old = {a["name"] for a in existing.get("assets", [])}
    return same and incoming <= set(missing) and not old.intersection(map(os.path.basename, files))


def current_digests(tag):
    response = gh("api", f"repos/{REPO}/releases/tags/{tag}", capture=True)
    return {entry["name"]: entry.get("digest") for entry in json.loads(response.stdout)["assets"]}


def repair_uploads(tags, existing, files, manifests):
    """Preflight every release: retries may resume identical uploads but never overwrite data."""
    expected = {a["name"]: "sha256:" + a["sha256"] for a in existing}
    incoming = {os.path.basename(f): (f, "sha256:" + sha256(f)) for f in files}
    payload = {}
    for tag in tags:
        listing = current_digests(tag)
        for name, digest in expected.items():
            if listing.get(name) != digest:
                raise RuntimeError(f"{tag}: published digest for {name} differs from state")
        payload[tag] = []
        for name, (path, digest) in incoming.items():
            if name in listing:
                if listing[name] != digest:
                    raise RuntimeError(f"{tag}: {name} already exists with different bytes")
            else:
                payload[tag].append(path)
    for tag, upload in payload.items():
        if upload:
            gh("release", "upload", tag, "--repo", REPO, *upload)
    gh("release", "upload", tags[0], "--repo", REPO, "--clobber", *manifests)


def main() -> int:
    with open(os.path.join(ROOT, "build", "discovered.json"), encoding="utf-8") as fh:
        discovered = {a["id"]: a for a in json.load(fh)}
    wanted = json.loads(os.environ.get("MATRIX", "[]"))
    state = {}
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as fh:
            state = json.load(fh)
    with open(os.path.join(HERE, "DEBRAND_REV"), encoding="utf-8") as fh:
        rev = fh.read().strip()
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    failed = []
    published = 0
    for item in wanted:
        app_id = item["id"]
        app = discovered[app_id]
        folder = os.path.join(ROOT, "dist", app_id)
        files = sorted(os.path.join(folder, f) for f in os.listdir(folder)) if os.path.isdir(folder) else []
        files = [f for f in files if os.path.isfile(f) and not re.search(r"SHA256SUMS(\.txt)?$", f)]
        previous = state.get(app_id, {})
        if not publishable(item, previous, rev, files):
            failed.append(f"{app_id} {app['version']} (no usable build for the current release plan)")
            continue
        repair = item["repair"]
        if not repair and not published and not release_exists(SUITE_TAG):
            gh("release", "create", SUITE_TAG, "--repo", REPO, "--title", "Craft App Suite", "--notes", "Wird gerade befüllt.", "--latest")
        sums = os.path.join(folder, "SHA256SUMS")
        tag = f"{app_id}-v{app['version']}"
        vtag = f"v{app['version']}"
        assets = list(previous["assets"]) if repair else []
        for f in files:
            name = os.path.basename(f)
            assets.append({"name": name, "size_bytes": os.path.getsize(f), "sha256": sha256(f),
                           "download_url": f"https://github.com/{REPO}/releases/download/{vtag}/{name}"})
        assets.sort(key=lambda a: a["name"])
        with open(sums, "w", encoding="utf-8", newline="\n") as fh:
            for a in assets:
                fh.write(f"{a['sha256']}  {a['name']}\n")
        sums_txt = sums + ".txt"
        shutil.copyfile(sums, sums_txt)
        upstream_url = f"https://github.com/storytold/{app['repo']}/releases/tag/{app['tag']}"
        if repair:
            repair_uploads((tag, vtag, SUITE_TAG), previous["assets"], files, (sums, sums_txt))
        else:
            notes = os.path.join(ROOT, "build", f"{app_id}.notes.md")
            with open(notes, "w", encoding="utf-8") as fh:
                fh.write(app_notes(app, upstream_url))
            title = f"{app['name']} {app['version']}"
            if release_exists(tag):
                gh("release", "edit", tag, "--repo", REPO, "--title", title, "--notes-file", notes, "--latest=false")
            else:
                gh("release", "create", tag, "--repo", REPO, "--title", title, "--notes-file", notes, "--latest=false")
            gh("release", "upload", tag, "--repo", REPO, "--clobber", *files, sums, sums_txt)
            if not release_exists(vtag):
                gh("release", "create", vtag, "--repo", REPO, "--title", f"Files for version {app['version']}",
                   "--notes", VERSION_NOTES.format(version=app["version"]), "--prerelease", "--latest=false")
            gh("release", "upload", vtag, "--repo", REPO, "--clobber", *files)
            listing = gh("release", "view", SUITE_TAG, "--repo", REPO, "--json", "assets", "--jq", ".assets[].name", capture=True).stdout.split()
            old = {a["name"] for a in previous.get("assets", [])}
            new = {a["name"] for a in assets}
            for name in listing:
                if (name in old or name.startswith(app_id + "-")) and name not in new:
                    gh("release", "delete-asset", SUITE_TAG, name, "--repo", REPO, "--yes")
            gh("release", "upload", SUITE_TAG, "--repo", REPO, "--clobber", *files)
        published += 1

        state[app_id] = {
            "name": app["name"],
            "tagline": app.get("tagline", ""),
            "repo": app["repo"],
            "upstream_tag": app["tag"],
            "version": app["version"],
            "tag": tag,
            "debrand_rev": rev,
            "published_at": now,
            "notes": app_notes(app, upstream_url),
            "assets": assets,
        }
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    if published:
        # one SHA256SUMS for the whole suite
        lines = []
        for app_id, s in sorted(state.items()):
            lines += [f"{a['sha256']}  {a['name']}" for a in s["assets"]]
        suite_sums = os.path.join(ROOT, "build", "SHA256SUMS")
        with open(suite_sums, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        shutil.copyfile(suite_sums, suite_sums + ".txt")
        gh("release", "upload", SUITE_TAG, "--repo", REPO, "--clobber", suite_sums, suite_sums + ".txt")
        notes = os.path.join(ROOT, "build", "suite.notes.md")
        with open(notes, "w", encoding="utf-8") as fh:
            fh.write(suite_notes(state))
        gh("release", "edit", SUITE_TAG, "--repo", REPO, "--title", f"Craft App Suite ({now[:10]})", "--notes-file", notes, "--latest")

    with open(os.path.join(ROOT, "build", "failed.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(failed))
    print(f"published {published}, failed {len(failed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
