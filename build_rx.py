#!/usr/bin/env python3
"""
ELRS Unified Firmware Builder
=============================

Build a per-target ExpressLRS firmware binary from the official sources.

Why this exists
---------------
ExpressLRS 4.x uses "unified" targets: the official release ships *source only*,
and the per-target hardware description (product name, Lua name, pin layout,
power tables) is appended to the compiled image as a small binary blob.
Because of that, there is no downloadable `firmware.bin` for any single board --
you have to build it. Doing that by hand involves patching the build config in
two places and passing a `board_config`, which is easy to get wrong.

This script automates the whole flow end to end:

    source zip  +  targets/hardware repo  +  domain define  ->  firmware.bin.gz

Usage
-----
    python build_rx.py --target bayckrc.rx_900.nano --domain FCC_915
    python build_rx.py --target bayckrc.rx_900.nano --domain FCC_915 --version 4.1.0
    python build_rx.py --list bayckrc            # list targets for a vendor

Requirements
------------
    python -m pip install platformio
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Pinned upstream inputs
# ---------------------------------------------------------------------------

#: ExpressLRS source, by release tag.
SOURCE_URL = "https://codeload.github.com/ExpressLRS/ExpressLRS/zip/refs/tags/{version}"

#: Hardware layouts + the targets.json index (this is what `src/hardware/` is).
TARGETS_URL = "https://codeload.github.com/ExpressLRS/targets/zip/refs/heads/master"

#: Pinned mavlink C library. Upstream pulls this over `git+https`, which forces
#: a git client install. We consume the same commit as a plain zip instead so
#: the build works on machines without git.
MAVLINK_SHA = "e54a8d2e8cf7985e689ad1c8c8f37dc0800ea87b"
MAVLINK_ZIP = f"https://codeload.github.com/mavlink/c_library_v2/zip/{MAVLINK_SHA}"

#: Regulatory domains accepted by the firmware, mapped to the define name.
DOMAINS = {
    "AU_915": "AU_915",
    "EU_868": "EU_868",
    "IN_866": "IN_866",
    "FCC_915": "FCC_915",
    "ISM_2400": "ISM_2400",
    "EU_CE_2400": "EU_CE_2400",
}

DEFAULT_TIMEOUT = 300


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def log(message: str) -> None:
    print(f"==> {message}", flush=True)


def fail(message: str) -> "NoReturn":  # type: ignore[valid-type]
    print(f"ERROR: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def download(url: str, dest: Path, timeout: int = DEFAULT_TIMEOUT) -> Path:
    """Download `url` to `dest`, skipping if it already exists."""
    if dest.exists() and dest.stat().st_size > 0:
        log(f"cached: {dest.name} ({dest.stat().st_size // 1024} KiB)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"downloading: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "elrs-unified-builder"})
    with urllib.request.urlopen(request, timeout=timeout) as response, dest.open("wb") as handle:
        shutil.copyfileobj(response, handle)
    log(f"saved: {dest.name} ({dest.stat().st_size // 1024} KiB)")
    return dest


def unzip_flat(zip_path: Path, dest: Path, strip_root: bool = True) -> Path:
    """Extract a zip; codeload archives wrap everything in one top-level folder."""
    if dest.exists() and any(dest.iterdir()):
        log(f"already extracted: {dest}")
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        root = ""
        if strip_root and names:
            first = names[0].split("/")[0]
            if first and all(n.split("/")[0] == first for n in names):
                root = first + "/"
        for member in archive.infolist():
            if member.is_dir():
                continue
            target = dest / member.filename[len(root):]
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)
    log(f"extracted: {dest}")
    return dest


def find_target(entry: dict, dotted: str) -> dict:
    """Resolve `vendor.family.variant` inside targets.json."""
    node = entry
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            fail(f"target '{dotted}' not found in targets.json")
        node = node[part]
    if not isinstance(node, dict) or "product_name" not in node:
        fail(f"'{dotted}' is not a target (no product_name)")
    return node


# ---------------------------------------------------------------------------
# Build steps
# ---------------------------------------------------------------------------

def prepare_source(work: Path, version: str) -> Path:
    zip_path = download(SOURCE_URL.format(version=version), work / f"ExpressLRS-{version}.zip")
    root = unzip_flat(zip_path, work / f"ExpressLRS-{version}")
    if not (root / "src" / "platformio.ini").exists():
        fail(f"source tree looks wrong: {root}")
    return root


def prepare_hardware(source: Path, work: Path) -> None:
    zip_path = download(TARGETS_URL, work / "targets-master.zip")
    staging = unzip_flat(zip_path, work / "targets-master")
    hardware = source / "src" / "hardware"
    if hardware.exists():
        shutil.rmtree(hardware)
    # `src/hardware/` is exactly the layout of the targets repo.
    shutil.copytree(staging, hardware)
    log(f"staged hardware definitions: {hardware}")


def patch_mavlink_dep(source: Path) -> None:
    """Replace the git+https mavlink dependency with the equivalent zip URL.

    Upstream lib_deps pulls mavlink over git, so PlatformIO demands a git client.
    The exact same commit is available as a codeload zip, and PlatformIO happily
    treats a plain archive URL as a library source. This keeps the build working
    on machines (and CI images) without git.
    """
    ini = source / "src" / "targets" / "common.ini"
    text = ini.read_text(encoding="utf-8")
    pattern = re.compile(r"^mavlink_lib_dep\s*=.*$", re.MULTILINE)
    if not pattern.search(text):
        fail(f"could not find mavlink_lib_dep in {ini}")
    if MAVLINK_ZIP in text:
        log("mavlink dependency already uses the zip URL")
        return
    ini.write_text(pattern.sub(f"mavlink_lib_dep = {MAVLINK_ZIP}", text), encoding="utf-8")
    log("patched mavlink dependency: git+https -> codeload zip")


def patch_board_config(source: Path, env: str, target: str) -> None:
    """Pin the per-target hardware config so the build never prompts interactively.

    Without `board_config` the post-build script asks which product to embed
    (and dies with EOFError when stdin is not a TTY).
    """
    env_header = f"[env:{env}]"
    for ini in sorted((source / "src" / "targets").glob("*.ini")):
        text = ini.read_text(encoding="utf-8")
        if env_header not in text:
            continue
        if f"board_config = {target}" in text:
            log(f"board_config already pinned in {ini.name}")
            return
        # Insert right after the env header line.
        patched = text.replace(
            env_header,
            f"{env_header}\nboard_config = {target}",
            1,
        )
        ini.write_text(patched, encoding="utf-8")
        log(f"pinned board_config = {target} in {ini.name}")
        return
    fail(f"env '{env}' not found in src/targets/*.ini")


def write_user_defines(source: Path, domain: str) -> None:
    defines = [
        f"-DRegulatory_Domain_{DOMAINS[domain]}",
        "-DAUTO_WIFI_ON_INTERVAL=60",
        "-DLOCK_ON_FIRST_CONNECTION",
    ]
    path = source / "src" / "user_defines.txt"
    path.write_text("\n".join(defines) + "\n", encoding="ascii")
    log(f"wrote user_defines.txt: {' '.join(defines)}")


def run_build(source: Path, env: str) -> None:
    cmd = [sys.executable, "-u", "-m", "platformio", "run", "-e", env]
    log(" ".join(cmd))
    result = subprocess.run(cmd, cwd=source / "src")
    if result.returncode != 0:
        fail(f"platformio build failed (exit {result.returncode})")


def collect_artifact(source: Path, env: str, out_dir: Path, name: str) -> tuple[Path, bytes, str]:
    build_dir = source / "src" / ".pio" / "build" / env
    gz = build_dir / "firmware.bin.gz"
    if not gz.exists():
        fail(f"expected artifact missing: {gz}")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{name}.bin"
    shutil.copy2(gz, target)

    # Decompress for inspection. The web updater detects gzip by the 0x1F magic byte,
    # so the compressed file is what gets shipped.
    raw = gzip.decompress(gz.read_bytes())
    probe = raw.decode("latin-1")
    return target, raw, probe


def describe(probe: str, raw: bytes, gz_path: Path, product: str, lua: str) -> dict:
    return {
        "artifact": gz_path.name,
        "size_gzip": gz_path.stat().st_size,
        "size_raw": len(raw),
        "sha256_gzip": hashlib.sha256(gz_path.read_bytes()).hexdigest(),
        "sha256_raw": hashlib.sha256(raw).hexdigest(),
        "target_config_embedded": product in probe and lua in probe,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def list_targets(vendor: str, work: Path) -> None:
    zip_path = download(TARGETS_URL, work / "targets-master.zip")
    staging = unzip_flat(zip_path, work / "targets-master")
    data = json.loads((staging / "targets.json").read_text(encoding="utf-8"))
    vendor_node = data.get(vendor)
    if vendor_node is None:
        fail(f"vendor '{vendor}' not in targets.json")
    for family, variants in vendor_node.items():
        if not isinstance(variants, dict):
            continue
        for variant, config in variants.items():
            if isinstance(config, dict) and "product_name" in config:
                print(f"{vendor}.{family}.{variant}\t{config['product_name']}\t{config.get('platform')}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build an ExpressLRS unified firmware image")
    parser.add_argument("--target", help="dotted target path, e.g. bayckrc.rx_900.nano")
    parser.add_argument("--domain", default="FCC_915", choices=sorted(DOMAINS), help="regulatory domain")
    parser.add_argument("--version", default="4.1.0", help="ExpressLRS release tag")
    parser.add_argument("--env", help="override the PlatformIO environment name")
    parser.add_argument("--workdir", default="_build", help="scratch directory")
    parser.add_argument("--out", default="out", help="output directory")
    parser.add_argument("--list", metavar="VENDOR", help="list targets for a vendor and exit")
    args = parser.parse_args()

    work = Path(args.workdir).resolve()
    work.mkdir(parents=True, exist_ok=True)

    if args.list:
        list_targets(args.list, work)
        return

    if not args.target:
        parser.error("--target is required (or use --list VENDOR)")

    source = prepare_source(work, args.version)
    prepare_hardware(source, work)

    targets_index = json.loads((source / "src" / "hardware" / "targets.json").read_text(encoding="utf-8"))
    config = find_target(targets_index, args.target)

    env = args.env or f"{config['firmware']}_via_WIFI"
    log(f"target : {args.target}")
    log(f"product: {config['product_name']}  (lua: {config['lua_name']})")
    log(f"env    : {env}")
    log(f"domain : {args.domain}")

    patch_mavlink_dep(source)
    patch_board_config(source, env, args.target)
    write_user_defines(source, args.domain)
    run_build(source, env)

    name = f"ELRS-v{args.version}-{args.target.replace('.', '_')}-{args.domain}"
    artifact, raw, probe = collect_artifact(source, env, Path(args.out).resolve(), name)

    info = describe(probe, raw, artifact, config["product_name"], config["lua_name"])
    info.update(
        {
            "target": args.target,
            "product_name": config["product_name"],
            "lua_name": config["lua_name"],
            "env": env,
            "domain": args.domain,
            "elrs_version": args.version,
        }
    )
    (artifact.parent / f"{name}.json").write_text(json.dumps(info, indent=2), encoding="utf-8")

    if config["product_name"] not in probe or config["lua_name"] not in probe:
        fail("target config was NOT appended to the image -- do not flash this file")

    log(f"OK: {artifact}")
    log(f"SHA256: {info['sha256_gzip']}")


if __name__ == "__main__":
    main()
