#!/usr/bin/env python3
"""Raise the pinned typst.ts and Typst versions together.

Usage:
    python scripts/bump_typst.py latest          # print a newer typst.ts release, if there is one
    python scripts/bump_typst.py bump 0.8.0-rc4  # write it into every place that pins a version
    python scripts/bump_typst.py check           # fail if those places disagree (offline)

The Typst version, the Rust toolchain and wasm-bindgen follow from the typst.ts release.
Afterwards run `scripts/vendor.py --typst` and tools/compiler/build.sh, see tools/compiler/README.md. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "Myriad-Dreamin/typst.ts"
_RELEASE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?")
# typst.ts release whose compiler is one patch release behind the CLI. Gone with the next update.
_KNOWN_SKEW = ("0.8.0-rc3", "0.15.0", "0.15.1")

# name -> (file, pattern around the version). Every match of a pattern must agree.
TS_PINS = {
    "vendor.py": ("scripts/vendor.py", r'^TYPST_TS = "([^"]+)"'),
    "build.sh": ("tools/compiler/build.sh", r"^tag=v(\S+)"),
    "NOTICE": ("NOTICE", r"@myriaddreamin/typst-[\w.-]+ (\d\S*)"),
    "tools/compiler/README.md": ("tools/compiler/README.md", r"`typst-ts-web-compiler` (\d\S*)"),
}
CLI_PINS = {
    "Dockerfile": ("Dockerfile", r"^ENV TYPST_VERSION=(\S+)"),
    "package_index.py": ("backend/services/package_index.py", r"^TYPST_VERSION = \((\d+, \d+, \d+)\)"),
    "NOTICE bundle": ("NOTICE", r"bundles Typst (\d+\.\d+\.\d+)"),
    "NOTICE CLI": ("NOTICE", r"Server-side CLI: Typst (\d+\.\d+\.\d+)"),
    "50-preview.js": ("web/js/50-preview.js", r"bundles Typst (\d+\.\d+\.\d+)"),
    "50-preview.js CLI": ("web/js/50-preview.js", r"= CLI (\d+\.\d+\.\d+)"),
}
# Checksums of the CLI archives the Dockerfile and the workflows download.
CLI_SUMS = {arch: ("Dockerfile", rf'"{arch}-unknown-linux-musl"; TYPST_SHA256="([0-9a-f]{{64}})"') for arch in ("x86_64", "aarch64")}
# What the built compiler contains, and what builds it.
BUILD_PINS = {key: ("tools/compiler/build.sh", rf"\b{key}=([\d.]+)") for key in ("typst", "rust", "bindgen")}


def _read(root: Path, path: str) -> str:
    return (root / path).read_bytes().decode("utf-8")


def _find(root: Path, path: str, pattern: str) -> list[str]:
    hits = re.findall(pattern, _read(root, path), re.M)
    if not hits:
        raise SystemExit(f"no version found in {path} (pattern {pattern})")
    return [h.replace(", ", ".") for h in hits]


def _set(root: Path, path: str, pattern: str, value: str) -> None:
    def repl(m: re.Match[str]) -> str:
        new = value.replace(".", ", ") if ", " in m[1] else value
        return m[0][: m.start(1) - m.start()] + new + m[0][m.end(1) - m.start():]

    _find(root, path, pattern)
    (root / path).write_bytes(re.sub(pattern, repl, _read(root, path), flags=re.M).encode("utf-8"))


def _agree(root: Path, pins: dict[str, tuple[str, str]], what: str) -> tuple[str, list[str]]:
    found = {name: sorted(set(_find(root, *pin))) for name, pin in pins.items()}
    values = sorted({v for hits in found.values() for v in hits})
    if len(values) == 1:
        return values[0], []
    listed = ", ".join(f"{name}: {'/'.join(hits)}" for name, hits in found.items())
    return values[0], [f"{what} versions disagree ({listed})"]


def check(root: Path = ROOT) -> list[str]:
    ts, problems = _agree(root, TS_PINS, "typst.ts")
    cli, more = _agree(root, CLI_PINS, "Typst CLI")
    problems += more
    built = _find(root, *BUILD_PINS["typst"])[0]
    if built != cli and (ts, built, cli) != _KNOWN_SKEW:
        problems.append(f"preview compiler has Typst {built}, the CLI is {cli}")

    entry = json.loads(_read(root, "vendor/manifest.json"))["entry"]
    for key, stem in (("typst", "typst-all-in-one"), ("typst-renderer-wasm", "typst-renderer"),
                      ("typst-compiler-wasm", "typst-compiler")):
        if not re.fullmatch(rf"{stem}-{re.escape(ts)}(-map)?-[0-9a-f]+\.(js|wasm)", entry[key]):
            problems.append(f"vendor/{entry[key]} is not from typst.ts {ts}")
    # The crate folders are part of the compiler's panic messages, so the wasm names its Typst version.
    wasm = (root / "vendor" / entry["typst-compiler-wasm"]).read_bytes()
    inside = sorted({v.decode() for v in re.findall(rb"typst-assets-(\d+\.\d+\.\d+)", wasm)})
    if inside != [built]:
        problems.append(f"the vendored compiler contains Typst {'/'.join(inside) or 'unknown'}, build.sh says {built}")
    for path in ("web/js/50-preview.js",):
        for name in re.findall(r"/vendor/(typst-[\w.-]+?\.(?:js|wasm))", _read(root, path)):
            if name not in entry.values():
                problems.append(f"{path} loads /vendor/{name}, which the manifest does not list")
    for path in (".github/workflows/ci.yml", ".github/workflows/typst-compiler.yml"):
        if re.search(r"typst/releases/download/v\d", _read(root, path)):
            problems.append(f"{path} pins Typst itself instead of reading it from the Dockerfile")
    return problems


def _get(url: str) -> bytes:
    headers = {"User-Agent": "typst-editor-bump"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
            return r.read()
    except urllib.error.URLError as e:
        raise SystemExit(f"cannot fetch {url}: {e}") from None


def _order(version: str) -> tuple[int, ...] | None:
    m = _RELEASE.fullmatch(version)
    return (int(m[1]), int(m[2]), int(m[3]), int(m[4] or 10**6)) if m else None


def newer(current: str, tags: list[str]) -> str:
    """The newest release above `current`, without the v, or "". Release candidates count."""
    now = _order(current)
    assert now
    found = sorted((key, tag) for tag in tags if (key := _order(tag)) and key > now)
    return found[-1][1].removeprefix("v") if found else ""


def upstream(version: str) -> dict[str, str]:
    """Typst, Rust and wasm-bindgen of a typst.ts release, from its own lock file."""
    base = f"https://raw.githubusercontent.com/{REPO}/v{version}"
    lock = _get(f"{base}/Cargo.lock").decode("utf-8")
    info = {}
    for key, crate in (("typst", "typst"), ("bindgen", "wasm-bindgen")):
        m = re.search(rf'^name = "{crate}"\r?\nversion = "([^"]+)"', lock, re.M)
        if not m:
            raise SystemExit(f"typst.ts {version}: no {crate} in Cargo.lock")
        info[key] = m[1]
    rust = re.search(r'^channel = "([\d.]+)"', _get(f"{base}/rust-toolchain.toml").decode("utf-8"), re.M)
    if not rust:
        raise SystemExit(f"typst.ts {version}: no Rust version in rust-toolchain.toml")
    info["rust"] = rust[1]
    return info


def checksums(typst: str) -> dict[str, str]:
    """SHA-256 of the CLI archive per architecture, as GitHub publishes them for the release."""
    release = json.loads(_get(f"https://api.github.com/repos/typst/typst/releases/tags/v{typst}"))
    digests = {a["name"]: (a.get("digest") or "").removeprefix("sha256:") for a in release["assets"]}
    found = {arch: digests.get(f"typst-{arch}-unknown-linux-musl.tar.xz", "") for arch in CLI_SUMS}
    for arch, digest in found.items():
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SystemExit(f"Typst {typst}: no checksum published for {arch}")
    return found


def bump(version: str, info: dict[str, str], sums: dict[str, str], root: Path = ROOT) -> None:
    for pin in TS_PINS.values():
        _set(root, *pin, version)
    for pin in CLI_PINS.values():
        _set(root, *pin, info["typst"])
    for arch, pin in CLI_SUMS.items():
        _set(root, *pin, sums[arch])
    for key, pin in BUILD_PINS.items():
        _set(root, *pin, info[key])


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("command", choices=("latest", "bump", "check"))
    ap.add_argument("version", nargs="?", help="typst.ts release, for bump")
    args = ap.parse_args()
    if args.command == "check":
        problems = check()
        print("\n".join(problems) or "Typst pins agree")
        return 1 if problems else 0
    if args.command == "latest":
        releases = json.loads(_get(f"https://api.github.com/repos/{REPO}/releases?per_page=30"))
        print(newer(_find(ROOT, *TS_PINS["vendor.py"])[0], [r["tag_name"] for r in releases]))
        return 0
    version = (args.version or "").removeprefix("v")
    if not _order(version):
        ap.error("bump needs a release like 0.8.0 or 0.8.0-rc4")
    info = upstream(version)
    now = _find(ROOT, *CLI_PINS["Dockerfile"])[0]
    if (_order(info["typst"]) or ()) < (_order(now) or ()):
        raise SystemExit(f"typst.ts {version} has Typst {info['typst']}, older than the server's {now}")
    bump(version, info, checksums(info["typst"]))  # the server needs the CLI of exactly this version
    print(f"typst.ts {version}: Typst {info['typst']}, Rust {info['rust']}, wasm-bindgen {info['bindgen']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
