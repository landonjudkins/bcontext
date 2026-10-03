import contextlib
import io
import os
import subprocess
import tempfile
import unittest

from bcontext.cli import clone, init, remote
from bcontext.service import Refused
from bcontext.store import StoreError

from helpers import TREE_SPEC, descend, log, make_store, service


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=True).stdout


def quietly(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        fn(*args)
    return out.getvalue()


class Syncing(unittest.TestCase):
    def setUp(self):
        self.bare = tempfile.mkdtemp(prefix="bcontext-remote-")
        git(self.bare, "init", "-q", "--bare", "-b", "main")
        self.a = make_store(TREE_SPEC)
        quietly(remote, self.a, self.bare)
        self.b = os.path.join(tempfile.mkdtemp(prefix="bcontext-clone-"), "store")
        self.clone_said = quietly(clone, self.bare, self.b)

    def test_a_clone_is_a_store(self):
        self.assertIn(f"cloned {len(TREE_SPEC)} nodes", self.clone_said)
        self.assertEqual(descend(service(self.b), "a/x")["text"], "x text")

    def test_a_write_is_pushed(self):
        svc = service(self.a)
        v = descend(svc, "a/x")["version"]
        said = svc.edit("a/x", v, "x text", "x words", "reword x")
        self.assertNotIn("not pushed", said)
        self.assertEqual(git(self.bare, "log", "-1", "--format=%s").strip(), "reword x")

    def test_a_new_search_sees_the_other_machine(self):
        svc = service(self.a)
        v = descend(svc, "a/x")["version"]
        svc.edit("a/x", v, "x text", "x words", "reword x")
        self.assertEqual(descend(service(self.b), "a/x")["text"], "x words")

    def test_a_write_from_a_stale_read_is_refused_after_the_pull(self):
        mine = service(self.b)
        v = descend(mine, "a/x")["version"]
        theirs = service(self.a)
        tv = descend(theirs, "a/x")["version"]
        theirs.edit("a/x", tv, "x text", "x theirs", "theirs")
        with self.assertRaisesRegex(Refused, "has changed since"):
            mine.edit("a/x", v, "x text", "x mine", "mine")
        self.assertEqual(log(self.b)[0], "theirs")

    def offline(self, write):
        url = git(self.b, "remote", "get-url", "origin").strip()
        git(self.b, "remote", "set-url", "origin", os.path.join(self.bare, "gone"))
        write(service(self.b))
        git(self.b, "remote", "set-url", "origin", url)

    def diverge(self, theirs, mine):
        theirs(service(self.a))
        self.offline(mine)
        return git(self.b, "rev-parse", "HEAD").strip()

    def edit(self, path, old, new, why):
        def write(svc):
            svc.edit(path, descend(svc, path)["version"], old, new, why)
        return write

    def make(self, path, why):
        def write(svc):
            descend(svc, path.rsplit("/", 1)[0])
            svc.create(path, path + " text", [], why)
        return write

    def test_writes_to_different_nodes_on_two_machines_both_stand(self):
        self.diverge(self.edit("a/y", "y text", "y theirs", "theirs"),
                     self.edit("b", "b text", "b mine", "mine"))
        mine = service(self.b)
        said = mine.edit("a/x", descend(mine, "a/x")["version"], "x text", "x mine", "later")
        self.assertNotIn("not pushed", said)
        self.assertEqual(log(self.b)[:4], ["later", "mine", "theirs", "seed"])
        self.assertEqual(git(self.bare, "log", "-1", "--format=%s").strip(), "later")
        self.assertEqual(descend(service(self.a), "a/y")["text"], "y theirs")

    def test_a_read_brings_the_other_machine_in_and_pushes_its_own(self):
        self.diverge(self.edit("a/y", "y text", "y theirs", "theirs"),
                     self.edit("b", "b text", "b mine", "mine"))
        self.assertEqual(descend(service(self.b), "a/y")["text"], "y theirs")
        self.assertEqual(git(self.bare, "log", "-1", "--format=%s").strip(), "mine")

    def test_the_same_node_changed_on_two_machines_is_left_for_a_person(self):
        head = self.diverge(self.edit("a/x", "x text", "x theirs", "theirs"),
                            self.edit("a/x", "x text", "x mine", "mine"))
        mine = service(self.b)
        with self.assertRaisesRegex(Refused, "both changed a/x;.*reconciled by hand"):
            mine.edit("b", descend(mine, "b")["version"], "b text", "b mine", "later")
        self.assertEqual(git(self.b, "rev-parse", "HEAD").strip(), head)
        self.assertFalse(os.path.exists(os.path.join(self.b, ".git", "rebase-merge")))
        self.assertEqual(git(self.b, "status", "--porcelain"), "")

    def test_writes_that_break_a_limit_together_are_left_for_a_person(self):
        with open(os.path.join(self.a, "bcontext.toml")) as f:
            toml = f.read().replace("max_children = 6", "max_children = 3")
        with open(os.path.join(self.a, "bcontext.toml"), "w") as f:
            f.write(toml)
        git(self.a, "commit", "-q", "-am", "three children")
        git(self.a, "push", "-q")
        git(self.b, "pull", "-q")
        head = self.diverge(self.make("a/z", "theirs"), self.make("a/w", "mine"))
        mine = service(self.b)
        with self.assertRaisesRegex(Refused, "cannot both stand: together a would have 4 children"):
            mine.edit("b", descend(mine, "b")["version"], "b text", "b mine", "later")
        self.assertEqual(git(self.b, "rev-parse", "HEAD").strip(), head)

    def test_a_child_left_under_a_moved_node_is_left_for_a_person(self):
        def move(svc):
            descend(svc, "a/x")
            descend(svc, "b")
            svc.move("a/x", "b/x", "theirs")
        head = self.diverge(move, self.make("a/x/k", "mine"))
        mine = service(self.b)
        with self.assertRaisesRegex(Refused, "a/x: a folder with no README.md"):
            mine.edit("b", descend(mine, "b")["version"], "b text", "b mine", "later")
        self.assertEqual(git(self.b, "rev-parse", "HEAD").strip(), head)
        self.assertEqual(git(self.b, "status", "--porcelain"), "")

    def test_an_unreachable_remote_leaves_the_commit_local(self):
        git(self.a, "remote", "set-url", "origin", os.path.join(self.bare, "gone"))
        svc = service(self.a)
        v = descend(svc, "a/x")["version"]
        said = svc.edit("a/x", v, "x text", "x words", "reword x")
        self.assertIn("not pushed", said)
        self.assertEqual(log(self.a)[0], "reword x")

    def test_a_commit_left_local_goes_out_with_the_next_search(self):
        self.offline(self.edit("a/x", "x text", "x mine", "mine"))
        self.assertEqual(git(self.bare, "log", "-1", "--format=%s").strip(), "seed")
        service(self.b).read("", "looking")
        self.assertEqual(git(self.bare, "log", "-1", "--format=%s").strip(), "mine")


class NetworkOutsideTheLock(unittest.TestCase):
    def setUp(self):
        self.bare = tempfile.mkdtemp(prefix="bcontext-remote-")
        git(self.bare, "init", "-q", "--bare", "-b", "main")
        self.a = make_store(TREE_SPEC)
        quietly(remote, self.a, self.bare)
        self.b = os.path.join(tempfile.mkdtemp(prefix="bcontext-clone-"), "store")
        quietly(clone, self.bare, self.b)

    def test_a_search_that_starts_below_the_root_sees_the_other_machine(self):
        mine = service(self.b)
        descend(mine, "a/x")
        mine.finish("answered")
        theirs = service(self.a)
        v = descend(theirs, "a/y")["version"]
        theirs.edit("a/y", v, "y text", "y theirs", "theirs")
        self.assertEqual(mine.read("a/y", "a sibling, in a new search")["text"], "y theirs")

    def test_fetch_and_push_happen_without_the_lock(self):
        svc = service(self.a)
        store = svc.store
        held = []
        locked, fetch, push = store.locked, store.fetch, store.push

        @contextlib.contextmanager
        def watching():
            with locked():
                held.append(True)
                try:
                    yield
                finally:
                    held.pop()

        calls = []
        store.locked = watching
        store.fetch = lambda: (calls.append(("fetch", bool(held))), fetch())[1]
        store.push = lambda: (calls.append(("push", bool(held))), push())[1]
        v = descend(svc, "a/x")["version"]
        svc.edit("a/x", v, "x text", "x words", "reword")
        self.assertIn(("fetch", False), calls)
        self.assertIn(("push", False), calls)
        self.assertNotIn(("fetch", True), calls)
        self.assertNotIn(("push", True), calls)

    def test_a_git_command_that_times_out_is_a_failure_not_a_crash(self):
        from bcontext import store as store_module
        real = store_module.subprocess.run

        def slow(cmd, *args, **kwargs):
            if "fetch" in cmd or "status" in cmd:
                raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))
            return real(cmd, *args, **kwargs)
        s = service(self.a).store
        store_module.subprocess.run = slow
        try:
            self.assertIn("took longer than 30 s", s.fetch())
            with self.assertRaisesRegex(StoreError, "took longer than 60 s"):
                s.git("status")
        finally:
            store_module.subprocess.run = real


class Starting(unittest.TestCase):
    def test_init_makes_a_store_holding_only_its_root(self):
        d = os.path.join(tempfile.mkdtemp(prefix="bcontext-init-"), "store")
        quietly(init, d, "where it starts")
        svc = service(d)
        root = svc.read("", "looking")
        self.assertEqual((root["text"], root["children"]), ("where it starts\n", []))
        svc.create("first", "first text", [], "the first node")
        self.assertEqual(log(d), ["the first node", "a new tree"])

    def test_init_never_writes_over_a_store(self):
        d = make_store(TREE_SPEC)
        with self.assertRaisesRegex(SystemExit, "not empty"):
            quietly(init, d, "again")


class Room(unittest.TestCase):
    def test_a_node_with_room_says_nothing(self):
        svc = service(make_store(TREE_SPEC))
        self.assertEqual(descend(svc, "a")["room"], [])

    def test_a_full_node_says_how_full(self):
        svc = service(make_store(TREE_SPEC, limits={"max_chars": 6}))
        self.assertIn("6 of 6 characters are used", descend(svc, "a")["room"])

    def test_a_node_that_takes_no_child_says_why(self):
        svc = service(make_store(TREE_SPEC, limits={"max_children": 2, "branching": 2}))
        room = descend(svc, "a")["room"]
        self.assertEqual(len(room), 1)
        self.assertIn("a new child here would be refused: a would have 3 children", room[0])


if __name__ == "__main__":
    unittest.main()
