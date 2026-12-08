"""The rules: what a session may read, what it must have read to write, and the writes themselves."""

import contextlib
import os
import re
import secrets

from .store import StoreError
from .tree import (NAME, TEXT_FILE, Node, join, name_of, parent_of, show, split, unhealthy_keys,
                   version_of, worsened)

VERDICTS = ("answered", "routed", "partly", "missed")


class Refused(Exception):
    """A read or write the rules do not allow, with what would make it allowed."""


class Search:
    """One descent from the root: the nodes it has read and the last one."""
    def __init__(self):
        self.id = secrets.token_hex(3)
        self.read = set()
        self.last = None


class Service:
    """One session's view of a store: its searches and the versions it has read."""
    def __init__(self, store):
        self.store = store
        self.ledger = {}
        self.searches = {}

    @property
    def limits(self):
        return self.store.config.limits

    def _search(self, name):
        key = name or "main"
        if key not in self.searches:
            self.searches[key] = Search()
        return self.searches[key]

    def _line(self, text, what):
        text = (text or "").strip()
        if not text:
            raise Refused(f"{what} is required: one line, at most {self.limits.reason_chars} characters")
        if "\n" in text:
            raise Refused(f"{what} must be one line")
        if any(ord(c) < 32 or ord(c) == 127 for c in text):
            raise Refused(f"{what} may not hold tabs or other control characters")
        if len(text) > self.limits.reason_chars:
            raise Refused(f"{what} is {len(text)} characters; the most is {self.limits.reason_chars}")
        return text

    def _verdict(self, search, verdict):
        if search.last is None:
            return None
        verdict = (verdict or "").strip().lower()
        if verdict not in VERDICTS:
            raise Refused(f"say what {show(search.last)} gave you: previous_verdict is one of "
                          + ", ".join(VERDICTS))
        return verdict

    def _node(self, tree, path, what="node"):
        node = tree.find(path)
        if node is None:
            raise Refused(f"there is no {what} at {show(join(split(path)))}")
        return node

    def read(self, path, reason, previous_verdict=None, search=None):
        path = join(split(path))
        s = self._search(search)
        starting = not s.read
        ahead = False
        if starting:
            self.store.fetch()
        with self.store.locked():
            if starting:
                with contextlib.suppress(StoreError):
                    ahead = self.store.sync()
            tree = self.store.load()
            node = self._node(tree, path)
            if path and parent_of(path) not in s.read:
                behind = [a for a in reversed(node.ancestors()) if not self._current(a)]
                if behind:
                    first = behind[0]
                    said = ("it has changed since you read it" if first.path in self.ledger
                            else "you have not read it")
                    raise Refused(f"read {show(first.path)} first: {said}, and a node opens only "
                                  "once everything above it has been read at its current version")
            reason = self._line(reason, "reason")
            verdict = self._verdict(s, previous_verdict)
            if verdict is not None:
                self._journal_verdict(s, verdict)
            self.store.journal_append(path, "\t".join([
                "visit", s.id, node.version[:8],
                "from " + show(s.last) if s.last is not None else "start", reason]))
            s.read.add(path)
            s.last = path
            self.ledger[path] = node.version
        if ahead:
            self.store.push()
        return {
            "path": path,
            "version": node.version,
            "children": [c.path for c in node.sorted_children()],
            "text": node.text,
            "room": self._room(tree, node),
        }

    def _room(self, tree, node):
        notes = []
        if len(node.text) >= 0.9 * self.limits.max_chars:
            notes.append(f"{len(node.text)} of {self.limits.max_chars} characters are used")
        after = tree.copy()
        made = after.find(node.path).add(Node("-probe", ""))
        try:
            self._judge(tree, after, created=made)
        except Refused as e:
            notes.append(f"a new child here would be refused: {e}")
        return notes

    def finish(self, previous_verdict, search=None):
        key = search or "main"
        s = self.searches.get(key)
        if s is None or s.last is None:
            raise Refused("nothing has been read since the last finish")
        verdict = self._verdict(s, previous_verdict)
        with self.store.locked():
            self._journal_verdict(s, verdict)
        del self.searches[key]
        return f"search {s.id} finished"

    def read_journal(self, path):
        path = join(split(path))
        with self.store.locked():
            self._node(self.store.load(), path)
            return self.store.journal_read(path)

    def clear_journal(self, path):
        path = join(split(path))
        with self.store.locked():
            self._node(self.store.load(), path)
            self.store.journal_clear(path)
        return f"journal of {show(path)} cleared"

    def _rekey(self, old, new):
        def moved(p):
            if p == old or p.startswith(old + "/"):
                return new + p[len(old):]
            return p
        self.ledger = {moved(p): v for p, v in self.ledger.items()}
        for search in self.searches.values():
            search.read = {moved(p) for p in search.read}
            if search.last is not None:
                search.last = moved(search.last)

    def _journal_verdict(self, search, verdict):
        if os.path.isdir(self.store.folder(search.last)):
            self.store.journal_append(search.last, f"verdict\t{search.id}\t{verdict}")

    def _current(self, node):
        return self.ledger.get(node.path) == node.version

    def _unread(self, nodes):
        return sorted({n.path for n in nodes if not self._current(n)})

    def _mastery(self, node, alpha):
        if not self._current(node):
            return 0.0
        if not node.children:
            return 1.0
        kids = node.sorted_children()
        return (1 - alpha) + alpha * sum(self._mastery(c, alpha) for c in kids) / len(kids)

    def _qualify(self, node, problems):
        q = self.store.config.qualify
        chain = list(reversed(node.ancestors())) + [node]
        missing = self._unread(chain)
        if missing:
            problems.append(f"to change {show(node.path)}, read at their current versions: "
                            + ", ".join(show(p) for p in missing))
        if q.stale:
            stale = sorted(n.path for n in node.below() if n.path in self.ledger and not self._current(n))
            if stale:
                problems.append(f"changed since you read them, below {show(node.path)}: "
                                + ", ".join(stale))
        if q.window > 0:
            unread = self._unread(node.below(q.window))
            if unread:
                problems.append(f"to change {show(node.path)}, read everything within {q.window} "
                                f"level(s) below it; not yet read: " + ", ".join(unread))
        if q.catch_up > 0 and node.children:
            since = self.store.last_written(node.path)
            changed = self.store.changed_below_since(node.path, since)
            near = [n for n in node.below(q.catch_up) if n.path in changed]
            unread = self._unread(near)
            if unread:
                problems.append(f"changed below {show(node.path)} since its own text was last "
                                f"written, and not yet read: " + ", ".join(unread))
        if q.mastery_alpha > 0 and q.mastery_target > 0 and node.children:
            kids = node.sorted_children()
            score = sum(self._mastery(c, q.mastery_alpha) for c in kids) / len(kids)
            if score < q.mastery_target:
                problems.append(f"you have read {score:.2f} of the subtree below {show(node.path)} "
                                f"by the mastery score; {q.mastery_target:.2f} is required")

    def _require(self, nodes, also=()):
        problems = []
        for n in also:
            missing = self._unread(list(reversed(n.ancestors())) + [n])
            if missing:
                problems.append("read at their current versions: " + ", ".join(show(p) for p in missing))
        seen = set()
        for n in nodes:
            if n is not None and n.key not in seen:
                seen.add(n.key)
                self._qualify(n, problems)
        if problems:
            raise Refused("you have not read enough to make this change. " + " | ".join(problems))

    def _patterns(self, path, before, after):
        for r in self.store.config.refuse:
            if r.applies_to(path) and r.count(after) > r.count(before):
                raise Refused(r.message)

    def _name(self, name):
        if not NAME.match(name or ""):
            raise Refused(f"'{name}' is not a node name: lowercase letters, digits and hyphens, "
                          "starting with a letter or digit")

    def _version(self, node, version, what="version"):
        if (version or "") != node.version:
            raise Refused(f"{show(node.path)} has changed since that {what} was read; read it again")

    def _judge(self, before, after, created=None):
        problems = worsened(before, after, self.limits)
        if created is not None:
            sick = unhealthy_keys(before, self.limits)
            for a in created.ancestors():
                if a.key in sick:
                    problems.insert(0, f"the subtree at {show(a.path)} is too deep for its size, and "
                                    "takes no new nodes until it is flattened or part of it moves "
                                    "somewhere shallower")
                    break
        if problems:
            raise Refused("; ".join(problems))

    def _clean(self):
        if self.store.dirty():
            raise Refused("the store has changes made outside bcontext; nothing can be written "
                          "until they are committed or undone by hand")
        try:
            self.store.sync()
        except StoreError as e:
            raise Refused(str(e)) from None

    def _write(self):
        self.store.fetch()
        return self.store.locked()

    @contextlib.contextmanager
    def _changing(self):
        self._renamed = []
        try:
            yield
        except BaseException as e:
            for src, dst in reversed(self._renamed):
                if os.path.exists(dst) and not os.path.exists(src):
                    os.rename(dst, src)
            self.store.discard()
            if isinstance(e, (StoreError, OSError)):
                raise Refused(f"nothing was written, and the store is as it was: {e}") from None
            raise

    def _rename(self, src, dst):
        os.rename(src, dst)
        self._renamed.append((src, dst))

    def _done(self, commit, what):
        failed = self.store.push()
        if failed:
            return f"{what} (commit {commit}, not pushed: {failed})"
        return f"{what} (commit {commit})"

    def edit(self, path, version, old, new, why):
        path = join(split(path))
        why = self._line(why, "why")
        with self._write():
            self._clean()
            tree = self.store.load()
            node = self._node(tree, path)
            self._version(node, version)
            start, end = self._passage(node, old)
            text = node.text[:start] + new + node.text[end:]
            self._patterns(path, node.text[start:end], new)
            after = tree.copy()
            after.find(path).text = text
            self._judge(tree, after)
            self._require([node])
            with self._changing():
                self.store.write_text(path, text)
                commit = self.store.commit(why)
            what = f"edited {show(path)}"
            self.ledger[path] = version_of(text)
        return self._done(commit, what)

    def _passage(self, node, old):
        if not old:
            return 0, len(node.text)
        count = node.text.count(old)
        if count == 1:
            start = node.text.index(old)
            return start, start + len(old)
        if count == 0 and old.strip():
            loose = re.compile(r"\s+".join(re.escape(p) for p in re.split(r"\s+", old)))
            found = list(loose.finditer(node.text))
            if len(found) == 1:
                return found[0].span()
            count = len(found)
        raise Refused(f"the old passage appears {count} times in {show(node.path)}, counting any run of "
                      "spaces and line breaks as the same; it must appear once, or be left empty to "
                      "replace the whole text")

    def history(self, path, count=5):
        path = join(split(path))
        with self.store.locked():
            node = self._node(self.store.load(), path)
            if not self._current(node):
                raise Refused(f"read {show(path)} first: its history opens once you have read it at "
                              "its current version")
            return self.store.history(path, max(1, min(int(count), 20)))

    def create(self, new_path, text, siblings_to_take, why):
        new_path = join(split(new_path))
        why = self._line(why, "why")
        take = [name_of(join(split(s))) or s for s in (siblings_to_take or [])]
        with self._write():
            self._clean()
            tree = self.store.load()
            if not new_path:
                raise Refused("the root already exists")
            parent = self._node(tree, parent_of(new_path), "parent")
            name = name_of(new_path)
            self._name(name)
            if name in parent.children:
                raise Refused(f"{new_path} already exists")
            if len(set(take)) != len(take):
                raise Refused("a sibling is named twice")
            for t in take:
                if t not in parent.children:
                    raise Refused(f"{t} is not a child of {show(parent.path)}")
            self._patterns(new_path, "", text or "")
            after = tree.copy()
            ap = after.find(parent.path)
            made = ap.add(Node(name, text or ""))
            for t in take:
                made.add(ap.remove(t))
            self._judge(tree, after, created=made)
            self._require([parent] + [parent.children[t] for t in take])
            with self._changing():
                os.mkdir(self.store.folder(new_path))
                self.store.write_text(new_path, text or "")
                for t in take:
                    self._rename(self.store.folder(join(split(parent.path) + [t])),
                                 self.store.folder(join(split(new_path) + [t])))
                commit = self.store.commit(why)
            what = f"created {new_path}"
            for t in take:
                self._rekey(join(split(parent.path) + [t]), join(split(new_path) + [t]))
            self.ledger[new_path] = version_of(text or "")
        return self._done(commit, what)

    def delete(self, path, version, why, parent_text=None, parent_version=None):
        path = join(split(path))
        why = self._line(why, "why")
        with self._write():
            self._clean()
            tree = self.store.load()
            node = self._node(tree, path)
            if not path:
                raise Refused("the root cannot be deleted")
            self._version(node, version)
            parent = node.parent
            if parent_text is not None:
                self._version(parent, parent_version, "parent_version")
                self._patterns(parent.path, parent.text, parent_text)
            for c in node.children:
                if c in parent.children and c != node.name:
                    raise Refused(f"{c} would rise into {show(parent.path)}, which already has a child "
                                  "by that name; rename one first")
            after = tree.copy()
            ap = after.find(parent.path)
            gone = ap.remove(node.name)
            for c in list(gone.children):
                ap.add(gone.remove(c))
            if parent_text is not None:
                ap.text = parent_text
            self._judge(tree, after)
            self._require([node, parent])
            folder = self.store.folder(path)
            journal = self.store.journal_read(path)
            with self._changing():
                for c in list(node.children):
                    self._rename(os.path.join(folder, c), self.store.folder(join(split(parent.path) + [c])))
                os.remove(os.path.join(folder, TEXT_FILE))
                if parent_text is not None:
                    self.store.write_text(parent.path, parent_text)
                commit = self.store.commit(why)
            if journal:
                self.store.journal_append(parent.path, journal)
            self.store.journal_clear(path)
            if os.path.isdir(folder) and not os.listdir(folder):
                os.rmdir(folder)
            what = f"deleted {path}; its children moved up to {show(parent.path)}"
            self.ledger.pop(path, None)
            for c in node.children:
                self._rekey(join(split(path) + [c]), join(split(parent.path) + [c]))
            if parent_text is not None:
                self.ledger[parent.path] = version_of(parent_text)
        return self._done(commit, what)

    def move(self, old_path, new_path, why, text=None, version=None):
        old_path = join(split(old_path))
        new_path = join(split(new_path))
        why = self._line(why, "why")
        with self._write():
            self._clean()
            tree = self.store.load()
            node = self._node(tree, old_path)
            if not old_path or not new_path:
                raise Refused("the root cannot be moved, and nothing can take its place")
            if new_path == old_path:
                raise Refused("the node is already there")
            if new_path.startswith(old_path + "/"):
                raise Refused("a node cannot move inside its own branch")
            dest = self._node(tree, parent_of(new_path), "new parent")
            name = name_of(new_path)
            self._name(name)
            if name in dest.children:
                raise Refused(f"{new_path} already exists")
            if text is not None:
                self._version(node, version)
                self._patterns(new_path, node.text, text)
            after = tree.copy()
            moving = after.find(old_path)
            after.find(node.parent.path).remove(node.name)
            moving.name = name
            after.find(dest.path).add(moving)
            if text is not None:
                moving.text = text
            self._judge(tree, after)
            self._require([node.parent, dest] + ([node] if text is not None else []), also=[node])
            with self._changing():
                self._rename(self.store.folder(old_path), self.store.folder(new_path))
                if text is not None:
                    self.store.write_text(new_path, text)
                commit = self.store.commit(why)
            what = f"moved {old_path} to {new_path}"
            self._rekey(old_path, new_path)
            if text is not None:
                self.ledger[new_path] = version_of(text)
        return self._done(commit, what)
