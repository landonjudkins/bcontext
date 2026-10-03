import os
import stat
import subprocess
import unittest

from bcontext.service import Refused

from helpers import descend, log, make_store, service

TREE = {"": "root", "a": "a text", "a/x": "x text", "a/y": "y text", "b": "b text", "b/z": "z text"}


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=True).stdout


class AFailedCommitWritesNothing(unittest.TestCase):
    def setUp(self):
        self.d = make_store(TREE)
        self.svc = service(self.d)
        self.hook = os.path.join(self.d, ".git", "hooks", "pre-commit")
        with open(self.hook, "w") as f:
            f.write("#!/bin/sh\necho no commits today >&2\nexit 1\n")
        os.chmod(self.hook, os.stat(self.hook).st_mode | stat.S_IEXEC)

    def snapshot(self):
        files = []
        for folder, dirs, names in os.walk(self.d):
            dirs[:] = [x for x in dirs if x != ".git"]
            for n in names:
                with open(os.path.join(folder, n)) as f:
                    files.append((os.path.relpath(os.path.join(folder, n), self.d), f.read()))
        return sorted(files)

    def refused_and_unchanged(self, write):
        before = self.snapshot()
        with self.assertRaisesRegex(Refused, "nothing was written, and the store is as it was:.*no commits today"):
            write()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(git(self.d, "status", "--porcelain", "--untracked-files=all"), "")
        self.assertEqual(log(self.d), ["seed"])
        os.remove(self.hook)
        write()
        self.assertEqual(len(log(self.d)), 2)

    def test_an_edit(self):
        v = descend(self.svc, "a/x")["version"]
        self.refused_and_unchanged(lambda: self.svc.edit("a/x", v, "x text", "x words", "reword"))

    def test_a_create_that_takes_siblings(self):
        descend(self.svc, "a/x")
        descend(self.svc, "a/y")
        self.refused_and_unchanged(lambda: self.svc.create("a/both", "both", ["x", "y"], "group"))

    def test_a_delete_that_lifts_children(self):
        v = descend(self.svc, "b/z")["version"]
        v = descend(self.svc, "b")["version"]
        descend(self.svc, "b/z")
        self.refused_and_unchanged(lambda: self.svc.delete("b", v, "drop b"))

    def test_a_move(self):
        descend(self.svc, "a/x")
        descend(self.svc, "b")
        self.refused_and_unchanged(lambda: self.svc.move("a/x", "b/x", "move x"))


class NoGitIdentity(unittest.TestCase):
    def test_a_write_commits_under_bcontext_when_git_knows_nobody(self):
        d = make_store(TREE)
        saved = dict(os.environ)
        try:
            for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
                os.environ.pop(k, None)
            os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="1",
                              GIT_CONFIG_KEY_0="user.useConfigOnly", GIT_CONFIG_VALUE_0="true")
            svc = service(d)
            v = descend(svc, "a/x")["version"]
            svc.edit("a/x", v, "x text", "x words", "reword")
            self.assertEqual(git(d, "log", "-1", "--format=%an <%ae>").strip(), "bcontext <bcontext@localhost>")
        finally:
            os.environ.clear()
            os.environ.update(saved)


if __name__ == "__main__":
    unittest.main()
