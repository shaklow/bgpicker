#!/usr/bin/env python3
"""Generate the exact Arch recipe for an immutable umbriel-arm64 revision."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = "shaklow/bgpicker"
BRANCH = "umbriel-arm64"
BASE = "37e261eed80efc57fefe2c50902d9d2703e039ca"  # published 0.1.0.umbriel1-3
PKG = "bgpicker-umbriel"
SERIES = "0.1.0.umbriel1"
BASE_REL = 3
PREFIX = "bgpicker-pacman-v"
DIR = "packaging/arch"
FILES = ("USAGE.md", "UPSTREAM-NOTICE")

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])

def planner(root, commit="HEAD", base=BASE):
    sha = git(root, "rev-parse", "--verify", commit + "^{commit}").decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Expected a full Git commit")
    try:
        count = int(git(root, "rev-list", "--first-parent", "--count", f"{base}..{sha}"))
        first_parent_base = git(root, "rev-parse", "--verify", f"{sha}~{count}").decode().strip()
    except subprocess.CalledProcessError as e:
        raise ValueError("Full first-parent history required (git fetch --unshallow for shallow clones)") from e
    if first_parent_base != base:
        raise ValueError("Revision is not a first-parent descendant of the published baseline")
    pkgrel = str(BASE_REL) + (f".{count}" if count else "")
    version = f"{SERIES}-{pkgrel}"
    return {"commit": sha, "distance": count, "pkgrel": pkgrel, "version": version, "tag": PREFIX + version}

def archived_sha(path, commit):
    # Check the archive belongs to the pinned commit before using its checksum.
    with tarfile.open(path, "r:gz") as tar:
        first = tar.next()
        if first is None or first.name.rstrip("/") != "bgpicker-" + commit or not first.isdir():
            raise ValueError("Unexpected source archive root")
        embedded = tar.pax_headers.get("comment")
        if (embedded or "").strip() != commit:
            raise ValueError("Missing or mismatched Git commit comment in source archive")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def render(root, plan, out, sha256):
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("Expected an exact source archive SHA-256")
    def src(name):
        return git(root, "show", f"{plan['commit']}:{DIR}/{name}")
    recipe = src("PKGBUILD").decode()
    if f"pkgver={SERIES}\n" not in recipe or f"pkgrel={BASE_REL}\n" not in recipe:
        raise ValueError("Base version changed: explicitly declare a new rolling series; never silently reset the counter")
    dest = Path(out)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError("Refusing to overwrite a non-empty output directory")
    dest.mkdir(exist_ok=True, parents=True)
    hashes = [sha256]
    for name in FILES:
        contents = src(name)
        (dest/name).write_bytes(contents)
        hashes.append(hashlib.sha256(contents).hexdigest())
    for pattern, value in [
        (r"^pkgrel=[0-9.]+$", "pkgrel=" + plan["pkgrel"]),
        (r"^_commit=[0-9a-f]{40}$", "_commit=" + plan["commit"]),
        (r"^sha256sums=\(.*\)$", "sha256sums=(" + " ".join("'" + s + "'" for s in hashes) + ")"),
    ]:
        recipe, n = re.subn(pattern, value, recipe, flags=re.M)
        if n != 1:
            raise ValueError("Unexpected package recipe layout: " + pattern)
    # The version/lineage tests create throwaway Git repositories in check().
    recipe = recipe.replace("checkdepends=(", "checkdepends=(git ", 1)
    if 'https://codeload.github.com/shaklow/bgpicker/tar.gz/$_commit' not in recipe:
        raise ValueError("Immutable codeload source URL missing")
    (dest/"PKGBUILD").write_text(recipe)
    (dest/"source.json").write_text(json.dumps({**plan, "archive_sha256": sha256}, indent=2) + "\n")

def get_archive(plan, folder):
    path = Path(folder)/"source.tar.gz"
    subprocess.run(["curl","--fail","--silent","--show-error","--location","--retry","3",
                    "--max-time","180","-o",str(path),f"https://codeload.github.com/{REPO}/tar.gz/{plan['commit']}"], check=True)
    return archived_sha(path, plan["commit"])

def gh(endpoint):
    target = f"repos/{REPO}/{endpoint}"
    if endpoint.startswith("git/matching-refs/"):
        pages = json.loads(subprocess.check_output(["gh","api","--paginate","--slurp",target]))
        return [ref for page in pages for ref in page]
    return json.loads(subprocess.check_output(["gh", "api", target]))

def refsha(obj, lookup):
    for _ in range(5):
        if not re.fullmatch(r"[0-9a-f]{40}", obj.get("sha") or ""):
            raise ValueError("Invalid tag target")
        if obj["type"] == "commit":
            return obj["sha"]
        if obj["type"] != "tag":
            break
        obj = lookup("git/tags/"+obj["sha"])["object"]
    raise ValueError("Not a commit tag")

def gate(plan, lookup=gh):
    head = lookup(f"git/ref/heads/{BRANCH}")["object"]
    if head["type"] != "commit" or head["sha"] != plan["commit"]:
        return "obsolete"
    # A full same-series scan is independent of release dates and also catches
    # branch force-rewrites that would give a different SHA the same ordinal.
    refs = lookup("git/matching-refs/tags/" + PREFIX + SERIES + "-")
    matched = None
    for ref in refs:
        name = ref["ref"].removeprefix("refs/tags/")
        match = re.fullmatch(re.escape(PREFIX + SERIES + "-") + r"([0-9]+)(?:\.([0-9]+))?", name)
        if not match:
            raise ValueError("Unexpected tag in this version series: " + name)
        rel, child = int(match[1]), int(match[2] or 0)
        if (rel, child) > (BASE_REL, plan["distance"]):
            return "obsolete"
        if (rel, child) == (BASE_REL, plan["distance"]):
            if name != plan["tag"] or refsha(ref["object"], lookup) != plan["commit"]:
                raise ValueError("Package version already belongs to another commit: " + name)
            matched = name
    if matched:
        release = lookup("releases/tags/"+matched)
        expected = {f"{PKG}-{plan['version']}-{a}.pkg.tar.zst" for a in ("aarch64","x86_64")}
        received = {a["name"] for a in release["assets"] if a.get("state")=="uploaded"
                    and re.fullmatch(r"sha256:[0-9a-f]{64}", a.get("digest") or "")
                    and a.get("size",0)>0}
        if release.get("draft") or not release.get("prerelease") or not expected <= received:
            raise ValueError("Existing tag is not a complete published input; refusing to overwrite")
        return "published"
    if not plan["distance"]:
        raise ValueError("The baseline must already be published")
    return "ready"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("plan", "gate", "recipe", "checksum"))
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--commit",default="HEAD")
    p.add_argument("--out",type=Path)
    p.add_argument("--checksum",help="CI: digest from the shared plan (makepkg rechecks it)")
    args=p.parse_args()
    plan=planner(args.root,args.commit)
    if args.action=="plan":
        print(json.dumps(plan));return
    if args.action=="gate":
        print(gate(plan));return
    d=args.checksum
    if d is None:
        with tempfile.TemporaryDirectory() as tmp:
            d=get_archive(plan,tmp)
    if args.action=="checksum":
        print(d);return
    if args.out is None:
        p.error("recipe needs --out DIR")
    render(args.root,plan,args.out,d)
    print(f"{PKG} {plan['version']} from {plan['commit']} (SHA-256 {d})")

if __name__=="__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))
