import os
import subprocess
import tempfile

from bcontext.config import Config, Limits, Qualify, Refusal, render
from bcontext.service import Service
from bcontext.store import Store

os.environ.setdefault("GIT_AUTHOR_NAME", "bcontext tests")
os.environ.setdefault("GIT_AUTHOR_EMAIL", "tests@bcontext.invalid")
os.environ.setdefault("GIT_COMMITTER_NAME", "bcontext tests")
os.environ.setdefault("GIT_COMMITTER_EMAIL", "tests@bcontext.invalid")

DATE = r"(^|[^0-9])20[0-9]{2}-[01][0-9]-[0-3][0-9]([^0-9]|$)"


def make_store(spec, limits=None, qualify=None, refuse=None):
    d = tempfile.mkdtemp(prefix="bcontext-test-")
    for path, text in spec.items():
        folder = os.path.join(d, *[p for p in path.split("/") if p])
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "README.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    with open(os.path.join(d, ".gitignore"), "w", newline="\n") as f:
        f.write(".journal\n")
    config = Config(Limits(**(limits or {})),
                    Qualify(**({"window": 0, "catch_up": 0, "stale": False} | (qualify or {}))),
                    [Refusal(**r) for r in (refuse or [])])
    with open(os.path.join(d, "bcontext.toml"), "w", newline="\n") as f:
        f.write(render(config))
    for args in (["init", "-q", "-b", "main"], ["config", "core.autocrlf", "false"], ["add", "-A", "."],
                 ["commit", "-q", "-m", "seed"]):
        subprocess.run(["git", "-C", d, *args], check=True)
    return d


def service(d):
    return Service(Store(d))


def descend(svc, path, search=None):
    parts = [p for p in path.split("/") if p]
    last = None
    for i in range(len(parts) + 1):
        p = "/".join(parts[:i])
        if svc.searches.get(search or "main") and p in svc.searches[search or "main"].read and i < len(parts):
            continue
        last = svc.read(p, "looking for something", "routed", search)
    return last


def read_all(svc, paths):
    for p in paths:
        descend(svc, p)


def log(d):
    return subprocess.run(["git", "-C", d, "log", "--format=%s"], capture_output=True,
                          text=True, check=True).stdout.split("\n")[:-1]


def status(d):
    return subprocess.run(["git", "-C", d, "status", "--porcelain", "--untracked-files=all"],
                          capture_output=True, text=True, check=True).stdout


TREE_SPEC = {"": "root", "a": "a text", "a/x": "x text", "a/y": "y text", "b": "b text"}
