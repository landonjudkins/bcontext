"""The bcontext command: serve a store, or make one by init, import or clone."""

import argparse
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import fields

from . import __version__
from .config import CONFIG_FILE, Config, ConfigError, load, render
from .store import Store, StoreError
from .tree import NAME, TEXT_FILE, describe, violations


def import_tree(source, target, drop=None, config_file=None):
    """Copy a folder-per-node tree into a new store, leaving behind anything that is not a node."""
    source = os.path.abspath(os.path.expanduser(source))
    target = os.path.abspath(os.path.expanduser(target))
    if not os.path.isfile(os.path.join(source, TEXT_FILE)):
        raise SystemExit(f"{source} has no {TEXT_FILE}; it is not the root of a tree")
    if os.path.exists(target) and os.listdir(target):
        raise SystemExit(f"{target} exists and is not empty; an import never writes over a store")
    pattern = re.compile(drop, re.MULTILINE) if drop else None
    copied, dropped, skipped = 0, 0, []
    for folder, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        rel = os.path.relpath(folder, source)
        rel = "" if rel == "." else rel
        for d in dirs:
            if not NAME.match(d) or not os.path.isfile(os.path.join(folder, d, TEXT_FILE)):
                skipped.append(os.path.join(rel, d))
        dirs[:] = [d for d in dirs if NAME.match(d) and os.path.isfile(os.path.join(folder, d, TEXT_FILE))]
        for f in files:
            if f != TEXT_FILE:
                skipped.append(os.path.join(rel, f))
        with open(os.path.join(folder, TEXT_FILE), encoding="utf-8") as fh:
            text = fh.read()
        if pattern:
            text, n = re.subn(pattern.pattern + r"\n(\n)?", "", text, count=1, flags=re.MULTILINE)
            dropped += n
        out = os.path.join(target, rel)
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, TEXT_FILE), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        copied += 1
    seal(target, f"import {copied} nodes from {source}", config_file)
    print(f"imported {copied} nodes into {target}; dropped {dropped} matching line(s)")
    if skipped:
        print(f"{len(skipped)} item(s) in the source were not nodes and were left behind:")
        for s in skipped:
            print(f"  {s}")
    report(target)


def seal(target, message, config_file=None):
    """Write a new store's settings and ignore file, and make its first commit."""
    with open(os.path.join(target, ".gitignore"), "w", newline="\n") as fh:
        fh.write(".journal\n")
    if config_file:
        shutil.copyfile(config_file, os.path.join(target, CONFIG_FILE))
    else:
        with open(os.path.join(target, CONFIG_FILE), "w", newline="\n") as fh:
            fh.write(render(Config()))
    for args in (["init", "-q", "-b", "main"], ["config", "core.autocrlf", "false"], ["add", "-A", "."]):
        done = subprocess.run(["git", "-C", target, *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if done.returncode != 0:
            raise StoreError(f"git {args[0]} failed in {target}: {done.stderr.strip()}")
    store = Store(target)
    store.git(*store._identity(), "commit", "-q", "-m", message)


def init(target, text, config_file=None):
    target = os.path.abspath(os.path.expanduser(target))
    if os.path.exists(target) and os.listdir(target):
        raise SystemExit(f"{target} exists and is not empty; init never writes over a store")
    os.makedirs(target, exist_ok=True)
    with open(os.path.join(target, TEXT_FILE), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text.rstrip("\n") + "\n")
    seal(target, "a new tree", config_file)
    print(f"a new store at {target}, holding only its root")


def report(target):
    """Print every limit the store already breaks."""
    store = Store(target)
    tree = store.load()
    lim = store.config.limits
    by_key = {n.key: n for n in tree.nodes()}
    found = sorted(violations(tree, lim), key=lambda k: by_key[k[1]].path)
    if found:
        print(f"{len(found)} limit(s) broken; the server refuses any write that makes one worse:")
        for kind, key in found:
            said = describe(kind, by_key[key], lim)
            for was, now in (("would be", "is"), ("would hold", "holds"), ("would have", "has")):
                said = said.replace(was, now)
            print("  " + said)


def remote(target, url):
    store = Store(target)
    store.git("remote", "add", "origin", url)
    store.git("push", "-q", "-u", "origin", "HEAD")
    print(f"{store.dir} now pulls from and pushes to {url}")


def clone(url, target):
    target = os.path.abspath(os.path.expanduser(target))
    if os.path.exists(target) and os.listdir(target):
        raise SystemExit(f"{target} exists and is not empty; a clone never writes over a store")
    cloned = subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=false", url, target],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if cloned.returncode != 0:
        raise StoreError(f"could not clone {url}: {cloned.stderr.strip()}")
    store = Store(target)
    print(f"cloned {len(store.load().nodes())} nodes into {target}")
    report(target)


def change(target, name, value):
    """Change one setting of a store, as a commit, and push it."""
    store = Store(target)
    with store.locked():
        if store.dirty():
            raise StoreError(f"{store.dir} has changes made outside bcontext; nothing was changed")
        failed = store.pull()
        if failed:
            raise StoreError(f"{failed}; nothing was changed")
        config = load(store.dir)
        section = next((s for s in (config.limits, config.qualify) if hasattr(s, name)), None)
        if section is None:
            known = [f.name for s in (config.limits, config.qualify) for f in fields(s)]
            raise ConfigError(f"there is no setting {name}; the settings are {', '.join(known)}")
        was = getattr(section, name)
        try:
            setattr(section, name, tomllib.loads(f"value = {value}")["value"])
        except (tomllib.TOMLDecodeError, KeyError):
            raise ConfigError(f"{name} cannot be {value!r}") from None
        if getattr(section, name) == was:
            print(f"{name} is already {value}")
            return
        try:
            with open(os.path.join(store.dir, CONFIG_FILE), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(render(config))
            store.config = load(store.dir)
            store.commit(f"{name} from {was} to {value}")
        except (ConfigError, StoreError):
            store.discard()
            raise
        failed = store.push()
    print(f"{name} is now {value}, from {was}; a server already running keeps the old value until it restarts")
    if failed:
        print(f"the change is committed here but was not pushed: {failed}")
    report(target)


def main(argv=None):
    try:
        run(argv)
    except (StoreError, ConfigError) as e:
        raise SystemExit(f"bcontext: {e}") from None


def run(argv):
    parser = argparse.ArgumentParser(prog="bcontext")
    parser.add_argument("--version", action="version", version=f"bcontext {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the MCP server over standard input and output")
    serve.add_argument("--store", default=os.environ.get("BCONTEXT_STORE"))
    ini = sub.add_parser("init", help="make a new store holding only a root")
    ini.add_argument("store")
    ini.add_argument("--text", default="The root of this project's documentation.",
                     help="the root's text")
    ini.add_argument("--config", help="a bcontext.toml to use instead of the defaults")
    imp = sub.add_parser("import", help="copy a folder-per-node tree into a new store")
    imp.add_argument("source")
    imp.add_argument("store")
    imp.add_argument("--drop", help="a regular expression; the first matching line of each node is removed")
    imp.add_argument("--config", help="a bcontext.toml to use instead of the defaults")
    rem = sub.add_parser("remote", help="give a store a remote, which the server then pulls from and pushes to")
    rem.add_argument("store")
    rem.add_argument("url")
    cln = sub.add_parser("clone", help="make a store on this machine from a remote")
    cln.add_argument("url")
    cln.add_argument("store")
    chg = sub.add_parser("set", help="change one of a store's settings")
    chg.add_argument("store")
    chg.add_argument("name", help="the setting, such as max_children")
    chg.add_argument("value")
    args = parser.parse_args(argv)
    if args.command == "serve":
        if not args.store:
            raise SystemExit("serve needs --store or BCONTEXT_STORE")
        from .server import build
        build(args.store).run("stdio")
    elif args.command == "init":
        init(args.store, args.text, args.config)
    elif args.command == "import":
        import_tree(args.source, args.store, args.drop, args.config)
    elif args.command == "remote":
        remote(args.store, args.url)
    elif args.command == "set":
        change(args.store, args.name, args.value)
    else:
        clone(args.url, args.store)
