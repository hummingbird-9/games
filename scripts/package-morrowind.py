#!/usr/bin/env python3
"""Build the self-contained Morrowind browser folder for the Hummingbird games CDN."""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

RELEASE = "v1.7.24"
RUNTIME_NAME = f"openmw-web-{RELEASE}.zip"
RUNTIME_URL = f"https://github.com/Virtastic/OpenTES3/releases/download/{RELEASE}/{RUNTIME_NAME}"
RUNTIME_SHA256 = "b8f877ea352c6a3787cade29040e1251a6a7324a0b672e7b1139e4b10b1886cb"
MAX_PART_BYTES = 20 * 1024 * 1024
MAX_COMMIT_BYTES = 750 * 1024 * 1024


def stop(message: str) -> None:
    raise SystemExit("STOP: " + message)


def git(args: list[str], *, capture: bool = False, input_text: str | None = None) -> str | None:
    result = subprocess.run(
        ["git", *args],
        input=input_text,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else None


def download_runtime(work: Path) -> Path:
    archive = work / RUNTIME_NAME
    if not archive.exists():
        print(f"Downloading pinned OpenMW-Web {RELEASE} browser bundle...")
        subprocess.run(
            [
                "curl", "--fail", "--location", "--retry", "5", "--retry-all-errors",
                RUNTIME_URL, "-o", str(archive),
            ],
            check=True,
        )
    digest = subprocess.check_output(["sha256sum", str(archive)], text=True).split()[0]
    if digest.lower() != RUNTIME_SHA256:
        stop(f"OpenMW-Web bundle checksum mismatch: {digest}")
    print(f"Verified {RUNTIME_NAME} SHA-256.")
    return archive


def find_web_root(extracted: Path) -> tuple[Path, str]:
    indexes = sorted(extracted.rglob("index.html"))
    if not indexes:
        stop("the pinned release archive contains no index.html.")
    print("Bundle index.html paths:", [p.relative_to(extracted).as_posix() for p in indexes[:30]])

    for index_path in indexes:
        root = index_path.parent
        page = index_path.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"__ENGINE_VER\s*=\s*['\"]([^'\"]+)['\"]", page)
        version = match.group(1) if match else ""
        engine_dir = root if not version or version.startswith("_") else root / "e" / version

        required = ("streamfs.js", "openmw.js", "openmw.wasm", "openmw.data")
        missing = [name for name in required if not (engine_dir / name).is_file()]
        if missing:
            print(
                "Runtime candidate", root.relative_to(extracted).as_posix(),
                "engine dir", engine_dir.relative_to(extracted).as_posix(),
                "missing", missing
            )
            continue

        if "mwdata-manifest.json" not in page:
            stop("release page does not include the hosted-data manifest loader.")
        print(
            "Verified runtime root", root.relative_to(extracted).as_posix(),
            "engine directory", engine_dir.relative_to(extracted).as_posix()
        )
        return root, version or RELEASE

    streamers = sorted(extracted.rglob("streamfs.js"))
    engines = sorted(extracted.rglob("openmw.js"))
    stop(
        "no content-versioned engine directory contains streamfs.js + openmw.js + "
        "openmw.wasm + openmw.data; streamfs=" +
        repr([p.relative_to(extracted).as_posix() for p in streamers[:30]]) +
        "; openmw.js=" +
        repr([p.relative_to(extracted).as_posix() for p in engines[:30]])
    )

def split_large_files(game_dir: Path) -> dict[str, dict[str, object]]:
    large: dict[str, dict[str, object]] = {}
    for path in sorted(game_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(game_dir).as_posix()
        if relative.startswith("game-data/") or relative == "large-files.json":
            continue
        original_size = path.stat().st_size
        if original_size <= MAX_PART_BYTES:
            continue

        parts = []
        with path.open("rb") as source:
            index = 0
            while True:
                block = source.read(MAX_PART_BYTES)
                if not block:
                    break
                part_path = Path(str(path) + f".cfpages-part-{index:04d}")
                with part_path.open("wb") as output:
                    output.write(block)
                parts.append({
                    "path": "Morrowind/" + part_path.relative_to(game_dir).as_posix(),
                    "size": len(block),
                })
                index += 1

        if sum(int(part["size"]) for part in parts) != original_size:
            stop("split-file size mismatch for " + relative)
        large[relative] = {"size": original_size, "parts": parts}
        path.unlink()

    (game_dir / "large-files.json").write_text(
        json.dumps(large, separators=(",", ":"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    oversized = [
        (p.relative_to(game_dir).as_posix(), p.stat().st_size)
        for p in game_dir.rglob("*")
        if p.is_file()
        and not p.relative_to(game_dir).as_posix().startswith("game-data/")
        and p.stat().st_size > MAX_PART_BYTES
    ]
    if oversized:
        stop("unsplit files remain: " + repr(oversized[:10]))
    print(f"Split {len(large):,} large runtime/data files into pieces of at most 20 MiB.")
    return large


def publish_new_files(game_dir: Path, parent: str, auth_header: str) -> str:
    existing_raw = subprocess.check_output([
        "git", "ls-tree", "-r", "-z", "--full-tree", parent, "--", "Morrowind"
    ])
    existing: dict[str, str] = {}
    for record in existing_raw.split(b"\0"):
        if not record:
            continue
        meta, raw_path = record.split(b"\t", 1)
        _mode, object_type, sha = meta.decode("ascii").split()
        if object_type == "blob":
            existing[raw_path.decode("utf-8")] = sha

    entries = []
    for path in sorted(game_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(game_dir.parent).as_posix()
        if relative.startswith("Morrowind/game-data/"):
            continue
        sha = git(["hash-object", "-w", str(path)], capture=True)
        if existing.get(relative) == sha:
            continue
        mode = "100755" if os.access(path, os.X_OK) else "100644"
        entries.append({
            "path": relative,
            "sha": sha,
            "size": path.stat().st_size,
            "mode": mode,
        })

    if not entries:
        print("Morrowind browser package is already up to date.")
        return parent

    batches = []
    batch = []
    batch_bytes = 0
    for entry in entries:
        if batch and batch_bytes + entry["size"] > MAX_COMMIT_BYTES:
            batches.append((batch, batch_bytes))
            batch, batch_bytes = [], 0
        if entry["size"] > MAX_COMMIT_BYTES:
            stop("a file exceeds the 750 MiB commit batch: " + entry["path"])
        batch.append(entry)
        batch_bytes += entry["size"]
    if batch:
        batches.append((batch, batch_bytes))

    total_bytes = sum(entry["size"] for entry in entries)
    print(
        f"Publishing {len(entries):,} files ({total_bytes / 1024**3:.2f} GiB) "
        f"in {len(batches)} commits."
    )

    for number, (items, byte_count) in enumerate(batches, start=1):
        git(["read-tree", parent])
        for item in items:
            git([
                "update-index", "--add", "--cacheinfo",
                f'{item["mode"]},{item["sha"]},{item["path"]}',
            ])
        tree = git(["write-tree"], capture=True)
        message = (
            f"Add Morrowind browser package ({number}/{len(batches)})\n\n"
            f"Engine: OpenMW-Web {RELEASE}\n"
            f"Files: {len(items)}; bytes: {byte_count}\n"
            "Game data: existing authorized Morrowind archive, extracted for streaming\n"
        )
        commit = subprocess.check_output(
            ["git", "commit-tree", tree, "-p", parent],
            input=message,
            text=True,
        ).strip()
        git(["update-ref", "refs/heads/main", commit, parent])
        git([
            "-c", f"http.extraheader={auth_header}",
            "push", "--porcelain", "origin", f"{commit}:refs/heads/main",
        ])
        parent = commit
        print(
            f"Published batch {number}/{len(batches)}: {len(items)} files, "
            f"{byte_count / 1024**2:.1f} MiB, commit {commit}"
        )

    remote = git([
        "-c", f"http.extraheader={auth_header}",
        "ls-remote", "origin", "refs/heads/main",
    ], capture=True).split()[0]
    if remote != parent:
        stop(f"remote main is {remote}, expected {parent}.")
    return parent


def main() -> None:
    if len(sys.argv) != 4:
        stop("usage: package-morrowind.py PARENT AUTH_HEADER WORK_DIR")
    parent, auth_header, work_arg = sys.argv[1:]
    work = Path(work_arg)
    game_dir = Path.cwd() / "Morrowind"
    runtime_archive = download_runtime(work)
    extracted_runtime = work / "runtime"
    if extracted_runtime.exists():
        shutil.rmtree(extracted_runtime)
    extracted_runtime.mkdir(parents=True)
    with zipfile.ZipFile(runtime_archive, "r") as archive:
        archive.extractall(extracted_runtime)

    web_root, engine_version = find_web_root(extracted_runtime)
    print(f"Using OpenMW-Web {RELEASE} web root: {web_root}")

    # Public package contains only the redistributable browser runtime and free demo.
    # Do not assemble, extract, or publish the separate retail Morrowind Data Files archive.
    shutil.copytree(web_root, game_dir, dirs_exist_ok=True)

    for html_path in game_dir.rglob("*.html"):
        page = html_path.read_text(encoding="utf-8")
        page = page.replace(
            "https://morrowind.virtastic.app/",
            "https://cdn.humming6ird-9.workers.dev/Morrowind/"
        )
        html_path.write_text(page, encoding="utf-8")

    (game_dir / "description.txt").write_text(
        "explore Vvardenfell through a browser-based OpenMW engine\\n",
        encoding="utf-8",
    )
    (game_dir / "README.md").write_text(
        "# The Elder Scrolls III: Morrowind — browser runtime\\n\\n"
        "This folder contains the prebuilt OpenMW-Web browser engine, its scripts and assets, "
        "the redistributable free demo world, and upstream license notices.\\n\\n"
        f"Engine bundle: OpenMW-Web {RELEASE}.\\n\\n"
        "Open launcher.html through the Hummingbird games CDN. Choose the free demo, or select "
        "the Data Files folder from a copy of Morrowind you own. Retail Morrowind Data Files "
        "are not included in this public runtime package and are never fetched from another website.\\n\\n"
        "The CDN supplies cross-origin isolation headers and reconstructs split large runtime "
        "files for HTTP Range reads. OpenMW-Web is GPL-3.0-or-later; retain the included license "
        "and third-party notices.\\n",
        encoding="utf-8",
    )

    if not (game_dir / "index.html").is_file() or not (game_dir / "launcher.html").is_file():
        stop("runtime page or launcher is missing.")
    split_large_files(game_dir)

    for required in (
        "index.html",
        "launcher.html",
        "large-files.json",
        "LICENSE",
        "THIRD-PARTY-LICENSES.md",
    ):
        if not (game_dir / required).is_file():
            stop("required output is missing: " + required)

    large_manifest = json.loads((game_dir / "large-files.json").read_text(encoding="utf-8"))
    engine_dir = game_dir / "e" / engine_version
    for required in ("streamfs.js", "openmw.js", "openmw.wasm", "openmw.data"):
        relative = "e/" + engine_version + "/" + required
        if not (engine_dir / required).is_file() and relative not in large_manifest:
            stop("versioned engine file is neither stored directly nor represented in large-files.json: " + relative)
    print(f"Prepared {len(large_manifest):,} large runtime assets; no retail game data included.")

    final_commit = publish_new_files(game_dir, parent, auth_header)
    print("Morrowind browser package is published at " + final_commit)


if __name__ == "__main__":
    main()
