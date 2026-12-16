"""What an experiment image contains, independent of when and where it was built (R17).

    python3 image_manifest.py collect OUT.json        (inside the image, stdlib only)
    python -m harness.runner.image_manifest compare A.json B.json
    python -m harness.runner.image_manifest digest A.json [--under /usr/lib]

An image id is the hash of the image's config, which holds the build time, so rebuilding the
same Containerfile gives a new id even when nothing inside changed; on two machines the ids
never match. The manifest records the content instead:

- Debian packages and their versions (``dpkg-query``), Python packages of every interpreter
  environment (``pip list``), the Claude Code version when there is one;
- one sha256 per file of the root file system with its mode and owner, but not its time;
  paths that change on every build without changing behavior are left out (``VOLATILE``).

``content_sha256`` hashes all of it: two images with the same value run the same software.
``collect`` runs inside the image with only the standard library, so it can be mounted into
any image; ``compare`` says which packages and files differ; ``digest`` prints short
per-directory hashes that two machines can diff without exchanging manifests.
"""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

# Changed by every build (logs, caches, timestamps of package tools) or by the container
# runtime (hostname, resolv.conf); none of them changes what the agent or the app runs.
VOLATILE = (
    "/proc", "/sys", "/dev", "/run", "/tmp", "/var/tmp", "/mnt", "/media",  # noqa: S108
    "/var/log", "/var/cache", "/var/lib/apt/lists", "/var/lib/dpkg/info/format",
    "/root/.cache", "/home/agent/.cache",
    "/out", "/sd",  # where image_repro_check.sh mounts this script and the manifests
    "/etc/hostname", "/etc/hosts", "/etc/resolv.conf", "/etc/mtab",
    "/.dockerenv",  # an empty file Docker puts into every container; podman does not
    "/var/lib/dpkg/status-old", "/var/lib/dpkg/diversions-old", "/etc/ld.so.cache",
    "/etc/shadow", "/etc/shadow-", "/etc/gshadow-", "/etc/passwd-", "/etc/group-",
)  # fmt: skip
# Byte-compiled caches hold the source file's mtime, so they differ between builds.
VOLATILE_SUFFIXES = (".pyc",)
SHADOW = ("/etc/shadow",)  # its "last changed" field is the build day; kept without that field


def _volatile(path: str) -> bool:
    return any(path == v or path.startswith(v + "/") for v in VOLATILE) or path.endswith(
        VOLATILE_SUFFIXES
    )


def _run(command: list[str]) -> str:
    try:
        out = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout if out.returncode == 0 else ""


def _file_hash(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _shadow_without_dates(path: str) -> str:
    """/etc/shadow with field 3 (days since the epoch of the last change) blanked."""
    lines = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\n").split(":")
            if len(fields) > 2:
                fields[2] = ""
            lines.append(":".join(fields))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def files(root: str = "/") -> dict[str, str]:
    """path -> "<type> <mode> <uid>:<gid> <sha256 | link target>" for every kept file."""
    found: dict[str, str] = {}

    def inside(path: str) -> str:  # the path as the image sees it, for the VOLATILE check
        rel = os.path.relpath(path, root)
        return "/" if rel == "." else "/" + rel

    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not _volatile(inside(os.path.join(directory, d))))
        for name in sorted(names) + [d for d in dirs if os.path.islink(os.path.join(directory, d))]:
            path = os.path.join(directory, name)
            if _volatile(inside(path)):
                continue
            try:
                info = os.lstat(path)
                meta = f"{stat.S_IMODE(info.st_mode):o} {info.st_uid}:{info.st_gid}"
                if stat.S_ISLNK(info.st_mode):
                    found[path] = f"link {meta} {os.readlink(path)}"
                elif stat.S_ISREG(info.st_mode):
                    found[path] = f"file {meta} {_file_hash(path)}"
            except OSError as err:
                found[path] = f"unreadable {err.errno}"
    for name in SHADOW:
        path = os.path.join(root, name.lstrip("/"))
        if os.path.isfile(path):
            found[path] = f"file-without-dates {_shadow_without_dates(path)}"
    return found


def pip_environments() -> dict[str, list[str]]:
    envs = {}
    for python in ("/usr/local/bin/python3", "/opt/harness/bin/python"):
        if os.path.exists(python):
            listed = _run(
                [python, "-m", "pip", "list", "--format=freeze", "--disable-pip-version-check"]
            )
            envs[python] = sorted(line for line in listed.splitlines() if line)
    return envs


def collect() -> dict[str, Any]:
    packages = _run(["dpkg-query", "-W", "-f", "${Package}=${Version}\n"])
    tree = files()
    manifest: dict[str, Any] = {
        "debian_packages": sorted(line for line in packages.splitlines() if line),
        "pip": pip_environments(),
        "claude_code": _run(["claude", "--version"]).strip() or None,
        "files": tree,
    }
    manifest["content_sha256"] = content_digest(manifest)
    manifest["file_count"] = len(tree)
    return manifest


def _kept(manifest: dict[str, Any]) -> dict[str, str]:
    return {p: v for p, v in manifest["files"].items() if not _volatile(p)}


def content_digest(manifest: dict[str, Any]) -> str:
    """content_sha256 under the current VOLATILE list, so older manifests can be re-hashed."""
    canonical = json.dumps(
        {
            "debian_packages": manifest["debian_packages"],
            "pip": manifest["pip"],
            "claude_code": manifest.get("claude_code"),
            "files": sorted(_kept(manifest).items()),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _hash_lines(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def digest(manifest: dict[str, Any], depth: int = 3) -> list[str]:
    """A short, shareable summary: one hash per package list and per directory down to
    ``depth``. Two machines diff these lines to find where their images differ without
    sending each other whole manifests."""
    tree = _kept(manifest)
    lines = [
        f"content_sha256 {content_digest(manifest)}",
        f"files {len(tree)}",
        f"claude {manifest.get('claude_code')}",
        f"debian {_hash_lines(manifest['debian_packages'])} {len(manifest['debian_packages'])}",
    ]
    for env, packages in sorted(manifest["pip"].items()):
        lines.append(f"pip {env} {_hash_lines(packages)} {len(packages)}")
    dirs: dict[str, list[str]] = {}
    for path, entry in sorted(tree.items()):
        parts = path.split("/")
        for level in range(1, min(depth, len(parts) - 2) + 1):  # directories only
            dirs.setdefault("/".join(parts[: level + 1]), []).append(f"{path} {entry}")
    lines += [f"dir {d} {_hash_lines(v)} {len(v)}" for d, v in sorted(dirs.items())]
    return lines


def _list_diff(a: list[str], b: list[str]) -> list[str]:
    return [f"- {x}" for x in sorted(set(a) - set(b))] + [f"+ {x}" for x in sorted(set(b) - set(a))]


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Which packages and files differ from a to b (``-`` only in a, ``+`` only in b).

    VOLATILE is applied again here, so manifests taken before a path was added to it can be
    compared without collecting them again; same_content is decided on what is left.
    """
    fa = {p: v for p, v in a["files"].items() if not _volatile(p)}
    fb = {p: v for p, v in b["files"].items() if not _volatile(p)}
    changed = sorted(p for p in set(fa) & set(fb) if fa[p] != fb[p])
    by_dir: dict[str, int] = {}
    for path in changed + sorted(set(fa) ^ set(fb)):
        top = "/".join(path.split("/")[:4])
        by_dir[top] = by_dir.get(top, 0) + 1
    pips = sorted(set(a["pip"]) | set(b["pip"]))
    return {
        "same_content": fa == fb
        and a["debian_packages"] == b["debian_packages"]
        and a["pip"] == b["pip"]
        and a.get("claude_code") == b.get("claude_code"),
        "claude_code": [a.get("claude_code"), b.get("claude_code")],
        "debian_packages": _list_diff(a["debian_packages"], b["debian_packages"]),
        "pip": {env: _list_diff(a["pip"].get(env, []), b["pip"].get(env, [])) for env in pips},
        "files_changed": changed,
        "files_only_in_a": sorted(set(fa) - set(fb)),
        "files_only_in_b": sorted(set(fb) - set(fa)),
        "by_directory": dict(sorted(by_dir.items(), key=lambda kv: -kv[1])),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect")
    c.add_argument("out", type=Path)
    d = sub.add_parser("compare")
    d.add_argument("a", type=Path)
    d.add_argument("b", type=Path)
    d.add_argument("--json", type=Path)
    g = sub.add_parser("digest", help="shareable per-directory hashes of a manifest")
    g.add_argument("manifest", type=Path)
    g.add_argument("--depth", type=int, default=3)
    g.add_argument("--under", help="list the file entries under this path instead")
    args = parser.parse_args(argv)
    if args.command == "digest":
        manifest = json.loads(args.manifest.read_text())
        if args.under:
            prefix = args.under.rstrip("/") + "/"
            for path, entry in sorted(_kept(manifest).items()):
                if path.startswith(prefix):
                    print(f"{path} {entry}")
            return 0
        print("\n".join(digest(manifest, args.depth)))
        return 0
    if args.command == "collect":
        manifest = collect()
        args.out.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
        print(f"{manifest['content_sha256']} {manifest['file_count']} files")
        return 0
    a, b = (json.loads(p.read_text()) for p in (args.a, args.b))
    result = compare(a, b)
    if args.json:
        args.json.write_text(json.dumps(result, indent=1) + "\n")
    print("aynı içerik" if result["same_content"] else "İÇERİK FARKLI")
    print(f"  claude: {result['claude_code'][0]} | {result['claude_code'][1]}")
    print(f"  debian paketleri: {len(result['debian_packages'])} fark")
    for line in result["debian_packages"][:20]:
        print(f"    {line}")
    for env, lines in result["pip"].items():
        print(f"  pip {env}: {len(lines)} fark")
        for line in lines[:10]:
            print(f"    {line}")
    n = (
        len(result["files_changed"])
        + len(result["files_only_in_a"])
        + len(result["files_only_in_b"])
    )
    changed, only_a = len(result["files_changed"]), len(result["files_only_in_a"])
    only_b = len(result["files_only_in_b"])
    print(f"  dosya: {changed} değişti, {only_a} yalnızca A'da, {only_b} yalnızca B'de")
    for top, count in list(result["by_directory"].items())[:15]:
        print(f"    {count:>6}  {top}")
    return 0 if result["same_content"] or n == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
