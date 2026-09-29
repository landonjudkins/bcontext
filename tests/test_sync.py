import contextlib
import io
import os
import subprocess
import tempfile
import unittest

from bcontext.cli import clone, remote
from bcontext.service import Refused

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

    def test_a_diverged_store_takes_no_write(self):
        theirs = service(self.a)
        tv = descend(theirs, "a/y")["version"]
        theirs.edit("a/y", tv, "y text", "y theirs", "theirs")
        with open(os.path.join(self.b, "b", "README.md"), "w") as f:
            f.write("b by hand")
        git(self.b, "commit", "-q", "-am", "by hand")
        mine = service(self.b)
        v = descend(mine, "a/x")["version"]
        with self.assertRaisesRegex(Refused, "diverged"):
            mine.edit("a/x", v, "x text", "x mine", "mine")

    def test_an_unreachable_remote_leaves_the_commit_local(self):
        git(self.a, "remote", "set-url", "origin", os.path.join(self.bare, "gone"))
        svc = service(self.a)
        v = descend(svc, "a/x")["version"]
        said = svc.edit("a/x", v, "x text", "x words", "reword x")
        self.assertIn("not pushed", said)
        self.assertEqual(log(self.a)[0], "reword x")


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
