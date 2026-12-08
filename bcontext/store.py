"""The store: a git repository holding one folder per node."""

import contextlib
import os
import subprocess
import time

try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

from .config import CONFIG_FILE, load
from .tree import (JOURNAL_FILE, NAME, TEXT_FILE, Node, Tree, join, name_of, parent_of, show, split,
                   worsened_between)


class StoreError(Exception):
    """A store that cannot be used, or a git command that failed."""


class Store:
    """Reads and writes a store's folders and commits, and keeps it in step with its remote."""
    def __init__(self, directory):
        self.dir = os.path.abspath(os.path.expanduser(directory))
        if not os.path.isdir(os.path.join(self.dir, ".git")):
            raise StoreError(f"{self.dir} is not a bcontext store: it has no git repository")
        if not os.path.isfile(os.path.join(self.dir, TEXT_FILE)):
            raise StoreError(f"{self.dir} is not a bcontext store: it has no root text")
        self.config = load(self.dir)

    def git(self, *args, check=True, timeout=60):
        try:
            out = subprocess.run(["git", "-C", self.dir, *args], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace",
                                 env=os.environ | {"GIT_TERMINAL_PROMPT": "0"}, timeout=timeout)
        except subprocess.TimeoutExpired:
            out = subprocess.CompletedProcess(args, 124, "", f"it took longer than {timeout} s")
        if check and out.returncode != 0:
            raise StoreError(f"git {' '.join(args)} failed: {out.stderr.strip()}")
        return out

    def upstream(self):
        out = self.git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False)
        return out.stdout.strip() if out.returncode == 0 else ""

    def fetch(self):
        if not self.upstream():
            return None
        fetched = self.git("fetch", "-q", check=False, timeout=30)
        if fetched.returncode != 0:
            return "the remote could not be reached: " + fetched.stderr.strip()
        return None

    def sync(self):
        """Bring in the remote's commits; return whether this machine has commits to push."""
        if not self.upstream():
            return False
        if self.git("merge", "--ff-only", "-q", "@{u}", check=False).returncode != 0:
            self.rebase()
        return self.git("rev-list", "--count", "@{u}..HEAD").stdout.strip() != "0"

    def pull(self):
        failed = self.fetch()
        if failed:
            return failed
        return self.push() if self.sync() else None

    def rebase(self):
        """Replay this machine's commits onto the remote's, or put everything back and refuse."""
        by_hand = "nothing can be written until the store and its remote are reconciled by hand"
        if self.dirty():
            raise StoreError(f"the store has diverged from its remote and has changes made outside "
                             f"bcontext; {by_hand}")
        mine = self.git("rev-parse", "HEAD").stdout.strip()
        theirs = self.git("rev-parse", "@{u}").stdout.strip()
        if self.git("rebase", "-q", theirs, check=False).returncode != 0:
            both = self.git("diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
            self.git("rebase", "--abort", check=False)
            nodes = sorted({show(parent_of(n)) if n.endswith(TEXT_FILE) else n for n in both})
            raise StoreError(f"this machine and the remote both changed {', '.join(nodes) or 'the same files'}; "
                             f"{by_hand}")
        broken = self.strays() + worsened_between(self.load_at(theirs), self.load(), self.config.limits)
        if broken:
            self.git("reset", "-q", "--hard", mine)
            raise StoreError("this machine's writes and the remote's cannot both stand: together "
                             + "; ".join(broken) + f"; {by_hand}")

    def load_at(self, commit):
        """Load the tree as it was at a commit."""
        names = self.git("ls-tree", "-r", "--name-only", commit).stdout.split("\n")
        texts = {}
        for n in names:
            if n == TEXT_FILE or n.endswith("/" + TEXT_FILE):
                texts[parent_of(n)] = self.git("show", f"{commit}:{n}").stdout
        tree = Tree(Node("", texts.get("", "")))
        for path in sorted(texts, key=lambda p: (len(split(p)), p)):
            parent = tree.find(parent_of(path)) if path else None
            if parent is not None and not name_of(path).startswith("."):
                parent.add(Node(name_of(path), texts[path]))
        return tree

    def push(self):
        if not self.upstream():
            return None
        pushed = self.git("push", "-q", check=False, timeout=30)
        return None if pushed.returncode == 0 else pushed.stderr.strip()

    @contextlib.contextmanager
    def locked(self):
        """Hold the store's lock, which orders the writes of every process."""
        with open(os.path.join(self.dir, ".git", "bcontext.lock"), "a+") as f:
            if fcntl is not None:
                fcntl.flock(f, fcntl.LOCK_EX)
            else:
                while True:
                    try:
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.05)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(f, fcntl.LOCK_UN)
                else:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def folder(self, path):
        return os.path.join(self.dir, *split(path))

    def load(self):
        root = Node("", self._text(self.dir))
        self._load_children(root, self.dir)
        return Tree(root)

    def _text(self, folder):
        with open(os.path.join(folder, TEXT_FILE), encoding="utf-8") as f:
            return f.read()

    def _load_children(self, node, folder):
        for entry in sorted(os.listdir(folder)):
            sub = os.path.join(folder, entry)
            if entry.startswith(".") or not os.path.isdir(sub):
                continue
            if not os.path.isfile(os.path.join(sub, TEXT_FILE)):
                continue
            child = node.add(Node(entry, self._text(sub)))
            self._load_children(child, sub)

    def strays(self):
        """Files and folders that are not part of any node."""
        out = []
        for folder, dirs, files in os.walk(self.dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            rel = os.path.relpath(folder, self.dir)
            rel = "" if rel == "." else rel
            for d in dirs:
                if not NAME.match(d):
                    out.append(f"{join(split(rel) + [d])}: not a valid node name")
                elif not os.path.isfile(os.path.join(folder, d, TEXT_FILE)):
                    out.append(f"{join(split(rel) + [d])}: a folder with no {TEXT_FILE}")
            for f in files:
                if f in (TEXT_FILE, JOURNAL_FILE) or (rel == "" and f in (CONFIG_FILE, ".gitignore")):
                    continue
                out.append(f"{join(split(rel) + [f])}: a file that is not part of any node")
        return out

    def dirty(self):
        return self.git("status", "--porcelain", "--untracked-files=all").stdout.strip()

    def write_text(self, path, text):
        with open(os.path.join(self.folder(path), TEXT_FILE), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def commit(self, why):
        self.git("add", "-A", ".")
        self.git(*self._identity(), "commit", "-q", "-m", why)
        return self.git("rev-parse", "--short", "HEAD").stdout.strip()

    def _identity(self):
        fallback = []
        for key, value in (("user.name", "bcontext"), ("user.email", "bcontext@localhost")):
            if self.git("config", key, check=False).returncode != 0:
                fallback += ["-c", f"{key}={value}"]
        return fallback

    def discard(self):
        self.git("reset", "-q", "--hard", "HEAD", check=False)
        self.git("clean", "-fdq", check=False)

    def last_written(self, path):
        rel = join(split(path) + [TEXT_FILE])
        return self.git("log", "-1", "--format=%H", "--", rel).stdout.strip()

    def history(self, path, count):
        rel = join(split(path) + [TEXT_FILE])
        out = self.git("log", f"-{count}", "--follow", "--format=commit %h  %s", "-p", "--unified=1",
                       "--no-color", "--", rel).stdout
        noise = ("diff --git ", "index ", "--- ", "+++ ", "similarity index", "rename from", "rename to",
                 "new file mode", "deleted file mode")
        return "\n".join(line for line in out.split("\n") if not line.startswith(noise))

    def changed_below_since(self, path, commit):
        """Paths of nodes below path whose text changed after commit."""
        prefix = join(split(path))
        spec = (prefix + "/") if prefix else "."
        names = self.git("diff", "--name-only", commit, "HEAD", "--", spec).stdout.split("\n") if commit else []
        out = set()
        own = join(split(path) + [TEXT_FILE])
        for n in names:
            if n.endswith("/" + TEXT_FILE) and n != own:
                out.add(n[: -len(TEXT_FILE) - 1])
        return out

    def journal_path(self, path):
        return os.path.join(self.folder(path), JOURNAL_FILE)

    def journal_append(self, path, line):
        with open(self.journal_path(path), "a", encoding="utf-8", newline="\n") as f:
            f.write(line.rstrip("\n") + "\n")

    def journal_read(self, path):
        p = self.journal_path(path)
        if not os.path.exists(p):
            return ""
        with open(p, encoding="utf-8") as f:
            return f.read()

    def journal_clear(self, path):
        p = self.journal_path(path)
        if os.path.exists(p):
            os.remove(p)
