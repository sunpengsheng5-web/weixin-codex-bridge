"""Check the public Windows downloads linked by the site without running them."""
import argparse
import hashlib
import http.client
import io
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit
import zipfile

from website.build import RELEASES, REPO

ASSET_HOSTS = {"github.com", "release-assets.githubusercontent.com",
               "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
MIB = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def download(url, limit):
    """Anonymous HTTPS only. Never log redirect URLs or pass credentials to a CDN."""
    for _ in range(6):
        target = urlsplit(url)
        require(target.scheme == "https" and target.hostname in ASSET_HOSTS and
                not target.username and not target.password and target.port in (None, 443),
                "Unexpected redirect")
        conn = http.client.HTTPSConnection(target.hostname, timeout=60)
        try:
            path = target.path + ("?" + target.query if target.query else "")
            conn.request("GET", path, headers={"User-Agent": "Weiqiao-Release-Check"})
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                url = urljoin(url, response.getheader("Location"))
                continue
            if response.status != 200:
                raise OSError(f"Download returned HTTP {response.status}")
            data = response.read(limit + 1)
            require(len(data) <= limit, "Asset exceeds allowed size")
            return data
        finally:
            conn.close()
    raise ValueError("Too many redirects")


def fetch(release, name, limit):
    base = f"{REPO}/releases/download/{release.tag}/"
    require(release.package == base + "Weiqiao-Windows-x64-portable.zip", "Unexpected download URL")
    for attempt in range(3):
        try:
            return download(base + name, limit)
        except (OSError, http.client.HTTPException) as error:
            if attempt == 2:
                raise RuntimeError(f"{release.tag}/{name} download failed ({type(error).__name__})") from None
            time.sleep(2 ** attempt)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify(key, release, read=fetch):
    name = release.package.rsplit("/", 1)[-1]
    raw = read(release, "SHA256SUMS.txt", 65536)
    sums = {}
    for line in raw.decode("ascii").splitlines():
        sha, sep, filename = line.partition("  ")
        require(sep and re.fullmatch("[a-f0-9]{64}", sha) and filename and filename not in sums,
                "Invalid checksum list")
        sums[filename] = sha
    require(sums.get(name) == release.sha, "Published checksum and site differ")

    def asset(label, size):
        data = read(release, label, size)
        require(digest(data) == sums.get(label), f"{label} checksum mismatch")
        print(release.tag, label, len(data), sums[label], flush=True)
        return data

    windows = asset(name, release.size)
    require(len(windows) == release.size, "Incorrect Windows ZIP size")
    with zipfile.ZipFile(io.BytesIO(windows)) as archive:
        require(archive.testzip() is None, "Windows ZIP is damaged")
        exe = digest(archive.read("Weiqiao/Weiqiao.exe"))
        if key == "stable":
            return  # The original stable ZIP predates build-info.json.
        info = json.loads(archive.read("Weiqiao/_internal/build-info.json"))

    manifest = json.loads(asset("release.json", 65536))
    require(manifest["repository"] == REPO and manifest["tag"] == release.tag
            and manifest["asset"] == name and manifest["sha256"] == release.sha
            and manifest["bytes"] == release.size and manifest["exeSha256"] == exe,
            "Release metadata does not describe this package")
    require(info["commit"] == manifest["commit"] and re.fullmatch("[0-9a-f]{40}", info["commit"])
            and info["version"] == manifest["version"] == release.tag[1:], "Build identity mismatch")
    source_name = f"weixin-codex-bridge-{release.tag}.zip"
    require(manifest["source"] == source_name and manifest["sourceSha256"] == sums.get(source_name),
            "Incorrect source asset")
    source = asset(source_name, 64 * MIB)
    with zipfile.ZipFile(io.BytesIO(source)) as archive:
        require(archive.comment == info["commit"].encode("ascii"), "Source revision mismatch")
    script = asset("install-preview.ps1", MIB).decode("utf-8-sig")
    pins = {"version": release.tag, "revision": info["commit"], "zipHash": release.sha,
            "treeHash": manifest["treeSha256"], "assetName": name, "zipLength": release.size}
    lines = script.splitlines()
    for label, value in pins.items():
        require(f"${label} = {value!r}" in lines, f"Incorrect installer setting for {label}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, help="Read local release directories instead of GitHub")
    args = parser.parse_args()

    def local(release, name, limit):
        path = args.dist / ("release-" + release.tag) / name
        require(path.stat().st_size <= limit, "Local file exceeds allowed size")
        return path.read_bytes()

    print("Checking local builds" if args.dist else "Checking public GitHub downloads", flush=True)
    for key, release in RELEASES.items():
        verify(key, release, local if args.dist else fetch)
        print(release.tag, "verified", flush=True)


if __name__ == "__main__":
    main()
