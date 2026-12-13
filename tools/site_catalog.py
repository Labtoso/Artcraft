"""Read the upstream signed catalog for website metadata only, never for install URLs."""
from __future__ import annotations

import base64
import re
import subprocess
import tempfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

CATALOG = "https://getartcraft.com/launcher-catalog.toml"
MAX_CATALOG = 1024 * 1024
# Same public key as storytold/craft-launcher v0.20.9,
# crates/core/assets/launcher-catalog-public-key.pem. Never use a key supplied by the feed.
PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEArvYP9xTYyIXT+nJ3kRzhHtkTqbC1UnDCHPvO8iP/qRs=
-----END PUBLIC KEY-----
"""
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9._-]*")


def verified_apps(catalog: bytes, signature: bytes) -> list[dict]:
    if not catalog or len(catalog) > MAX_CATALOG or len(signature) > 256:
        raise ValueError("unexpected upstream catalog or signature size")
    sig = base64.b64decode(signature.strip(), validate=True)
    if len(sig) != 64:
        raise ValueError("invalid upstream catalog signature length")
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        for file, value in (("catalog", catalog), ("signature", sig), ("key", PUBLIC_KEY)):
            (directory / file).write_bytes(value)
        result = subprocess.run(
            ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", "key",
             "-rawin", "-in", "catalog", "-sigfile", "signature"],
            cwd=directory, capture_output=True, timeout=15, check=False,
        )
        if result.returncode:
            raise ValueError("upstream catalog signature did not verify")
    entries = []
    for app in tomllib.loads(catalog.decode("utf-8"))["apps"]:
        app_id, repo, kind = app.get("id", ""), app.get("repo", ""), app.get("kind")
        if not ID.fullmatch(app_id) or not REPO.fullmatch(repo):
            continue
        if kind == "official" and not repo.lower().startswith("storytold/"):
            continue
        if kind not in {"official", "community"} or app_id == "artcraft-launcher":
            continue
        entries.append({
            "id": app_id, "name": app["name"], "tagline": app.get("tagline", ""),
            "repo": repo.split("/", 1)[1], "source": "https://github.com/" + repo, "kind": kind,
        })
    return entries


def fetch_verified_apps(captured: Path, cache: Path) -> list[dict]:
    name = "launcher-catalog.toml"
    signature_name = name + ".sig"

    def read_pair(folder: Path) -> tuple[bytes, bytes]:
        return (folder / name).read_bytes(), (folder / signature_name).read_bytes()

    def get(url: str, limit: int) -> bytes:
        request = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; ArtCraftWebsiteMirror/1.0)",
            "Accept": "application/toml, text/plain, application/octet-stream, */*",
        })
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read(limit + 1)

    try:
        pair = read_pair(captured)
    except FileNotFoundError:
        try:
            pair = get(CATALOG, MAX_CATALOG), get(CATALOG + ".sig", 256)
        except (urllib.error.URLError, TimeoutError) as upstream:
            print(f"::warning title=Upstream catalog::Fetch failed ({upstream}); checking last signed pair")
            try:
                pair = read_pair(cache)
            except FileNotFoundError as e:
                raise RuntimeError("no previously verified catalog; keeping the live site") from e
            return verified_apps(*pair)

    # A bad live signature is an error, never a reason to publish unsigned metadata.
    apps = verified_apps(*pair)
    cache.mkdir(parents=True, exist_ok=True)
    for filename, payload in zip((name, signature_name), pair):
        target = cache / filename
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_bytes(payload)
        temp.replace(target)
    return apps
