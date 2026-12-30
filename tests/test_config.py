import contextlib
import io
import os
import tempfile
import unittest

from bcontext.cli import main
from bcontext.config import Config, ConfigError, Refusal, load, render

from helpers import TREE, log, make_store, status


def settings(text):
    d = tempfile.mkdtemp(prefix="bcontext-config-")
    with open(os.path.join(d, "bcontext.toml"), "w") as f:
        f.write(text)
    return d


class Settings(unittest.TestCase):
    def refused(self, text, said):
        with self.assertRaisesRegex(ConfigError, said):
            load(settings(text))

    def test_good_settings_load(self):
        c = load(settings("[limits]\nmax_children = 4\nbranching = 2\n[qualify]\nstale = false\n"
                          "[[refuse]]\npattern = 'x+'\nmessage = 'no x'\nexcept_under = ['a']\n"))
        self.assertEqual((c.limits.max_children, c.limits.branching, c.qualify.stale), (4, 2.0, False))
        self.assertEqual(c.refuse[0].except_under, ["a"])

    def test_written_settings_read_back_whatever_the_text_holds(self):
        awkward = Refusal(r"it's \"quoted\" \d+", 'say "no"\tthere\\', ["a-b", "c"])
        self.assertEqual(load(settings(render(Config(refuse=[awkward])))).refuse, [awkward])

    def test_an_unknown_setting_names_the_nearest(self):
        self.refused("[limits]\nmax_child = 6\n", r"\[limits\] has no setting max_child; did you mean max_children\?")

    def test_an_unknown_section(self):
        self.refused("[limit]\nmax_children = 6\n", "has no section limit; the sections are limits, qualify and refuse")

    def test_a_wrong_type(self):
        self.refused("[limits]\nmax_chars = \"lots\"\n", r"max_chars must be a whole number, not 'lots'")
        self.refused("[qualify]\nstale = 1\n", "stale must be true or false, not 1")
        self.refused("[limits]\nmax_depth = 2.5\n", "max_depth must be a whole number, not 2.5")

    def test_a_number_out_of_range(self):
        self.refused("[limits]\nmax_chars = 0\n", "max_chars must be at least 1, not 0")
        self.refused("[qualify]\nmastery_target = 2\n", "mastery_target must be between 0 and 1, not 2")
        self.refused("[limits]\nbranching = 9\n", r"branching must be above 1 and at most max_children \(6\), not 9.0")

    def test_a_bad_refusal(self):
        self.refused("[[refuse]]\npattern = '('\nmessage = 'm'\n", "refusal 1: pattern is not a regular expression")
        self.refused("[[refuse]]\npattern = 'x'\n", "refusal 1 needs message, as text")
        self.refused("[[refuse]]\npattern = 'x'\nmessage = 'm'\nwhere = 'a'\n", "refusal 1 has no setting where")

    def test_a_file_that_is_not_toml(self):
        self.refused("[limits\n", "is not valid TOML")


class Changing(unittest.TestCase):
    def change(self, d, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            main(["set", d, *argv])
        return out.getvalue()

    def refused(self, d, said, *argv):
        before = log(d)
        with self.assertRaisesRegex(SystemExit, said):
            self.change(d, *argv)
        self.assertEqual((log(d), status(d)), (before, ""))

    def test_a_setting_changes_in_one_commit_and_keeps_the_rest(self):
        d = make_store(TREE, limits={"max_chars": 900}, refuse=[{"pattern": "x+", "message": "no x"}])
        self.assertIn("max_children is now 8, from 6", self.change(d, "max_children", "8"))
        c = load(d)
        self.assertEqual((c.limits.max_children, c.limits.max_chars, c.refuse[0].pattern), (8, 900, "x+"))
        self.assertEqual((log(d)[0], len(log(d)), status(d)), ("max_children from 6 to 8", 2, ""))

    def test_the_same_value_makes_no_commit(self):
        d = make_store(TREE)
        self.assertIn("already 6", self.change(d, "max_children", "6"))
        self.assertEqual(len(log(d)), 1)

    def test_a_bad_change_leaves_the_store_as_it_was(self):
        d = make_store(TREE)
        self.refused(d, "there is no setting max_child", "max_child", "8")
        self.refused(d, "must be at least 1", "max_children", "0")
        self.refused(d, "must be a whole number", "max_children", "2.5")
        self.refused(d, "branching must be above 1", "max_children", "2")
        self.refused(d, "cannot be", "max_children", "lots of them")

    def test_a_store_changed_by_hand_is_left_alone(self):
        d = make_store(TREE)
        with open(os.path.join(d, "a", "README.md"), "a") as f:
            f.write("by hand")
        with self.assertRaisesRegex(SystemExit, "changes made outside bcontext"):
            self.change(d, "max_children", "8")
        self.assertIn("a/README.md", status(d))


class OneLineErrors(unittest.TestCase):
    def said(self, *argv):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            main(list(argv))
        return str(caught.exception.code)

    def test_serving_a_folder_that_is_not_a_store(self):
        said = self.said("serve", "--store", tempfile.mkdtemp())
        self.assertRegex(said, r"^bcontext: .* is not a bcontext store: it has no git repository$")

    def test_serving_a_store_with_bad_settings(self):
        d = make_store(TREE)
        with open(os.path.join(d, "bcontext.toml"), "a") as f:
            f.write("oops = 1\n")
        said = self.said("serve", "--store", d)
        self.assertRegex(said, r"^bcontext: .*bcontext.toml: \[qualify\] has no setting oops")
        self.assertNotIn("Traceback", said)

    def test_cloning_from_nowhere(self):
        said = self.said("clone", os.path.join(tempfile.mkdtemp(), "missing"), os.path.join(tempfile.mkdtemp(), "s"))
        self.assertRegex(said, r"^bcontext: could not clone ")


if __name__ == "__main__":
    unittest.main()
