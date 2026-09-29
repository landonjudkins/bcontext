import argparse
import os
import re
import shutil
import subprocess
import sys

from .config import CONFIG_FILE, Config, render
from .store import Store
from .tree import NAME, TEXT_FILE, allowed_height, show, violations


def import_tree(source, target, drop=None, config_file=None):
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
        with open(os.path.join(out, TEXT_FILE), "w", encoding="utf-8") as fh:
            fh.write(text)
        copied += 1
    with open(os.path.join(target, ".gitignore"), "w") as fh:
        fh.write(".journal\n")
    if config_file:
        shutil.copyfile(config_file, os.path.join(target, CONFIG_FILE))
    else:
        with open(os.path.join(target, CONFIG_FILE), "w") as fh:
            fh.write(render(Config()))
    for args in (["init", "-q", "-b", "main"], ["add", "-A", "."],
                 ["commit", "-q", "-m", f"import {copied} nodes from {source}"]):
        subprocess.run(["git", "-C", target, *args], check=True)
    print(f"imported {copied} nodes into {target}; dropped {dropped} matching line(s)")
    if skipped:
        print(f"{len(skipped)} item(s) in the source were not nodes and were left behind:")
        for s in skipped:
            print(f"  {s}")


def check(target):
    store = Store(target)
    tree = store.load()
    lim = store.config.limits
    nodes = tree.nodes()
    found = violations(tree, lim)
    by_key = {n.key: n for n in nodes}
    print(f"{len(nodes)} nodes in {store.dir}")
    print(f"limits: {lim.max_children} children, {lim.max_chars} characters, depth {lim.max_depth}, "
          f"branching {lim.branching}, slack {lim.slack}")
    chars = sorted(len(n.text) for n in nodes)
    print(f"largest node {chars[-1]} characters, median {chars[len(chars) // 2]}; "
          f"deepest {max(n.depth() for n in nodes)} levels; "
          f"most children {max(len(n.children) for n in nodes)}")
    at_limit = [n for n in nodes if n.size() > 1 and n.height() == allowed_height(n.size(), lim)]
    print(f"{len(found)} violation(s) of {len(nodes)} nodes; {len(at_limit)} subtree(s) exactly at "
          "their balance allowance")
    for (kind, key), amount in sorted(found.items(), key=lambda kv: by_key[kv[0][1]].path):
        n = by_key[key]
        if kind == "balance":
            print(f"  too deep: {show(n.path)} holds {n.size()} nodes {n.height()} levels deep; "
                  f"allowed {allowed_height(n.size(), lim)}")
        else:
            print(f"  {kind}: {show(n.path)} ({amount})")
    for n in at_limit:
        print(f"  at its allowance: {show(n.path)} holds {n.size()} nodes {n.height()} levels deep")
    strays = store.strays()
    for s in strays:
        print(f"  stray: {s}")
    dirty = store.dirty()
    if dirty:
        print("the store has uncommitted changes made outside bcontext:\n" + dirty)
    return 1 if strays or dirty else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bcontext")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the MCP server over standard input and output")
    serve.add_argument("--store", default=os.environ.get("BCONTEXT_STORE"))
    imp = sub.add_parser("import", help="copy a folder-per-node tree into a new store")
    imp.add_argument("source")
    imp.add_argument("store")
    imp.add_argument("--drop", help="a regular expression; the first matching line of each node is removed")
    imp.add_argument("--config", help="a bcontext.toml to use instead of the defaults")
    chk = sub.add_parser("check", help="report a store's size, limits and every rule it breaks")
    chk.add_argument("store")
    args = parser.parse_args(argv)
    if args.command == "serve":
        if not args.store:
            raise SystemExit("serve needs --store or BCONTEXT_STORE")
        from .server import build
        build(args.store).run("stdio")
    elif args.command == "import":
        import_tree(args.source, args.store, args.drop, args.config)
    else:
        sys.exit(check(args.store))
