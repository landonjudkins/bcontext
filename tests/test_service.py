import os
import unittest

from bcontext.config import Limits
from bcontext.service import Refused
from bcontext.tree import allowed_height

from helpers import DATE, descend, log, make_store, read_all, service, status

TREE = {"": "root", "a": "a text", "a/x": "x text", "a/y": "y text", "b": "b text"}


def chain(n):
    spec = {"": "root"}
    path = ""
    for i in range(n):
        path = (path + "/" if path else "") + f"c{i}"
        spec[path] = f"node {i}"
    return spec


class Allowances(unittest.TestCase):
    def test_the_proposal_table(self):
        lim = Limits()
        want = {2: 3, 3: 3, 4: 4, 9: 4, 10: 5, 25: 5, 26: 6, 64: 6, 65: 7, 162: 7, 163: 8, 405: 8}
        self.assertEqual({n: allowed_height(n, lim) for n in want}, want)


class Reading(unittest.TestCase):
    def setUp(self):
        self.d = make_store(TREE)
        self.svc = service(self.d)

    def test_the_root_always_opens(self):
        self.assertEqual(self.svc.read("", "where is x?")["children"], ["a", "b"])

    def test_a_child_before_its_parent_is_refused(self):
        with self.assertRaisesRegex(Refused, "read the root first: you have not read it"):
            self.svc.read("a/x", "where is x?")

    def test_a_reason_is_required_and_short(self):
        for bad in ("", "   ", "two\nlines", "w" * 101, "a\ttab", "a\rreturn", "bell\a"):
            with self.assertRaises(Refused):
                self.svc.read("", bad)

    def test_a_verdict_is_required_after_the_first_read(self):
        self.svc.read("", "where is x?")
        with self.assertRaisesRegex(Refused, "previous_verdict"):
            self.svc.read("a", "where is x?")
        with self.assertRaisesRegex(Refused, "previous_verdict"):
            self.svc.read("a", "where is x?", "great")

    def test_sideways_and_back_up_are_allowed(self):
        descend(self.svc, "a/x")
        self.svc.read("a/y", "maybe here", "missed")
        self.svc.read("b", "or here", "missed")
        self.svc.read("", "back to the top", "missed")

    def test_finish_needs_a_read_and_closes_the_search(self):
        with self.assertRaisesRegex(Refused, "nothing has been read"):
            self.svc.finish("answered")
        descend(self.svc, "a")
        self.svc.finish("answered")
        with self.assertRaisesRegex(Refused, "nothing has been read"):
            self.svc.finish("answered")

    def test_a_new_search_opens_below_what_is_still_current(self):
        descend(self.svc, "a")
        self.svc.finish("answered")
        self.svc.read("a/y", "a sibling, without the root again")
        self.svc.read("b", "and across", "missed")

    def test_a_new_search_rereads_only_the_ancestor_that_changed(self):
        descend(self.svc, "a/x")
        self.svc.finish("answered")
        other = service(self.d)
        root = other.read("", "changing the a page")
        v = other.read("a", "changing the a page", "routed")["version"]
        other.read("a/x", "changing the a page", "routed")
        other.read("a/y", "changing the a page", "routed")
        other.edit("a", v, "a text", "a words", "reword a")
        with self.assertRaisesRegex(Refused, "read a first: it has changed since you read it"):
            self.svc.read("a/y", "a sibling")
        self.svc.read("a", "a again", "")
        self.svc.read("a/y", "a sibling", "routed")
        self.assertEqual(root["version"], self.svc.read("", "the root", "routed")["version"])

    def test_a_node_whose_ancestors_were_never_read_stays_shut(self):
        svc = service(make_store(TREE | {"b/z": "z text"}))
        descend(svc, "a")
        svc.finish("answered")
        with self.assertRaisesRegex(Refused, "read b first: you have not read it"):
            svc.read("b/z", "under b")

    def test_named_searches_are_separate(self):
        descend(self.svc, "a", search="one")
        self.svc.read("b", "theirs, below a root already read", search="two")
        with self.assertRaisesRegex(Refused, "previous_verdict"):
            self.svc.read("a/x", "mine", search="one")
        self.svc.read("a/x", "still mine", "routed", search="one")

    def test_the_journal_records_visits_and_verdicts_and_is_never_committed(self):
        self.svc.read("", "where is x?")
        self.svc.read("a", "where is x?", "routed")
        self.svc.finish("answered")
        root, a = self.svc.read_journal(""), self.svc.read_journal("a")
        self.assertIn("visit", root)
        self.assertIn("verdict", root)
        self.assertIn("routed", root)
        self.assertIn("from the root\twhere is x?", a)
        self.assertIn("answered", a)
        self.assertEqual(status(self.d), "")
        self.svc.clear_journal("a")
        self.assertEqual(self.svc.read_journal("a"), "")


class Editing(unittest.TestCase):
    def setUp(self):
        self.d = make_store(TREE, limits={"max_chars": 50},
                            refuse=[{"pattern": DATE, "message": "no dates", "except_under": ["b"]}])
        self.svc = service(self.d)

    def test_an_edit_is_one_commit_with_its_why(self):
        v = descend(self.svc, "a/x")["version"]
        self.svc.edit("a/x", v, "x text", "x words", "reword x")
        self.assertEqual(log(self.d)[0], "reword x")
        self.assertEqual(descend(self.svc, "a/x")["text"], "x words")

    def test_a_stale_version_is_refused(self):
        v = descend(self.svc, "a/x")["version"]
        other = service(self.d)
        ov = descend(other, "a/x")["version"]
        other.edit("a/x", ov, "x text", "x changed", "someone else")
        with self.assertRaisesRegex(Refused, "has changed since"):
            self.svc.edit("a/x", v, "x", "z", "mine")

    def test_the_old_passage_must_appear_once(self):
        v = descend(self.svc, "a/x")["version"]
        with self.assertRaisesRegex(Refused, "appears 0 times"):
            self.svc.edit("a/x", v, "nope", "z", "why")
        v = descend(self.svc, "a/y")["version"]
        self.svc.edit("a/y", v, "y text", "yy yy", "why")
        v = descend(self.svc, "a/y")["version"]
        with self.assertRaisesRegex(Refused, "appears 2 times"):
            self.svc.edit("a/y", v, "yy", "z", "why")

    def test_an_edit_over_the_character_limit_is_refused(self):
        v = descend(self.svc, "a/x")["version"]
        with self.assertRaisesRegex(Refused, "characters; the most is 50"):
            self.svc.edit("a/x", v, "x text", "x" * 60, "why")

    def test_a_node_already_over_may_shrink(self):
        d = make_store(TREE | {"a/x": "x" * 80}, limits={"max_chars": 50})
        svc = service(d)
        v = descend(svc, "a/x")["version"]
        svc.edit("a/x", v, "x" * 80, "x" * 70, "shorter")
        v = descend(svc, "a/x")["version"]
        with self.assertRaisesRegex(Refused, "characters"):
            svc.edit("a/x", v, "x" * 70, "x" * 75, "longer")

    def test_a_refused_pattern_is_refused_except_where_exempt(self):
        v = descend(self.svc, "a/x")["version"]
        with self.assertRaisesRegex(Refused, "no dates"):
            self.svc.edit("a/x", v, "x text", "x 2026-09-28", "dated")
        v = descend(self.svc, "b")["version"]
        self.svc.edit("b", v, "b text", "b 2026-09-28", "dated where allowed")

    def test_an_empty_old_replaces_the_whole_text_at_the_version_read(self):
        v = descend(self.svc, "a/x")["version"]
        self.svc.edit("a/x", v, "", "all new", "rewrite x")
        self.assertEqual(descend(self.svc, "a/x")["text"], "all new")
        with self.assertRaisesRegex(Refused, "has changed since"):
            self.svc.edit("a/x", v, "", "again", "from the old version")
        v = descend(self.svc, "a/x")["version"]
        with self.assertRaisesRegex(Refused, "no dates"):
            self.svc.edit("a/x", v, "", "x 2026-09-28", "dated")
        with self.assertRaisesRegex(Refused, "characters; the most is 50"):
            self.svc.edit("a/x", v, "", "x" * 60, "too long")

    def test_a_passage_matches_across_a_line_break(self):
        svc = service(make_store(TREE | {"a/x": "one two\nthree four"}))
        v = descend(svc, "a/x")["version"]
        svc.edit("a/x", v, "two three", "2 3", "across the wrap")
        self.assertEqual(descend(svc, "a/x")["text"], "one 2 3 four")

    def test_a_loose_match_must_still_be_unique(self):
        svc = service(make_store(TREE | {"a/x": "a b\nc a b\nc"}))
        v = descend(svc, "a/x")["version"]
        with self.assertRaisesRegex(Refused, "appears 2 times in a/x, counting any run of spaces"):
            svc.edit("a/x", v, "b c", "z", "twice")

    def test_history_shows_each_edit_with_its_why_once_the_node_is_read(self):
        with self.assertRaisesRegex(Refused, "read a/x first"):
            self.svc.history("a/x")
        other = service(self.d)
        v = descend(other, "a/x")["version"]
        other.edit("a/x", v, "x text", "x words", "someone else rewords x")
        descend(self.svc, "a/x")
        said = self.svc.history("a/x")
        self.assertIn("someone else rewords x", said)
        self.assertIn("-x text", said)
        self.assertIn("+x words", said)
        self.assertIn("seed", said)
        self.assertNotIn("diff --git", said)
        self.assertEqual(said.count("commit "), 1 + 1)
        self.assertEqual(self.svc.history("a/x", 1).count("commit "), 1)

    def test_history_follows_a_node_that_moved(self):
        v = descend(self.svc, "a/x")["version"]
        self.svc.edit("a/x", v, "x text", "x words", "before the move")
        descend(self.svc, "b")
        self.svc.move("a/x", "b/x", "move x under b")
        descend(self.svc, "b/x")
        said = self.svc.history("b/x")
        self.assertIn("move x under b", said)
        self.assertIn("before the move", said)

    def test_history_waits_for_a_reread_after_a_change(self):
        descend(self.svc, "a/x")
        other = service(self.d)
        v = descend(other, "a/x")["version"]
        other.edit("a/x", v, "x text", "x words", "changed")
        with self.assertRaisesRegex(Refused, "read a/x first"):
            self.svc.history("a/x")

    def test_the_store_must_hold_only_committed_changes(self):
        with open(os.path.join(self.d, "a", "x", "README.md"), "a") as f:
            f.write("hand edit")
        v = descend(self.svc, "a/y")["version"]
        with self.assertRaisesRegex(Refused, "outside bcontext"):
            self.svc.edit("a/y", v, "y text", "y", "why")


class WhoMayWrite(unittest.TestCase):
    def test_every_ancestor_must_be_current(self):
        d = make_store(TREE)
        svc, other = service(d), service(d)
        v = descend(svc, "a/x")["version"]
        av = descend(other, "a")["version"]
        other.edit("a", av, "a text", "a changed", "someone else")
        with self.assertRaisesRegex(Refused, "read at their current versions: a"):
            svc.edit("a/x", v, "x text", "x2", "mine")

    def test_a_window_of_one_needs_every_child(self):
        d = make_store(TREE, qualify={"window": 1})
        svc = service(d)
        v = descend(svc, "a")["version"]
        with self.assertRaisesRegex(Refused, "not yet read: a/x, a/y"):
            svc.edit("a", v, "a text", "a2", "why")
        read_all(svc, ["a/x", "a/y"])
        svc.edit("a", v, "a text", "a2", "why")

    def test_catch_up_needs_what_changed_below_since_the_last_write(self):
        spec = TREE | {"a/x/deep": "deep text"}
        d = make_store(spec, qualify={"window": 1, "catch_up": 2})
        svc, other = service(d), service(d)
        dv = descend(other, "a/x/deep")["version"]
        other.edit("a/x/deep", dv, "deep text", "deep changed", "below")
        read_all(svc, ["a/x", "a/y"])
        v = descend(svc, "a")["version"]
        with self.assertRaisesRegex(Refused, "since its own text was last written.*a/x/deep"):
            svc.edit("a", v, "a text", "a2", "why")
        descend(svc, "a/x/deep")
        svc.edit("a", v, "a text", "a2", "why")

    def test_nothing_stale(self):
        d = make_store(TREE, qualify={"stale": True})
        svc, other = service(d), service(d)
        read_all(svc, ["a/x"])
        v = descend(svc, "a")["version"]
        xv = descend(other, "a/x")["version"]
        other.edit("a/x", xv, "x text", "x changed", "someone else")
        with self.assertRaisesRegex(Refused, "changed since you read them, below a: a/x"):
            svc.edit("a", v, "a text", "a2", "why")
        descend(svc, "a/x")
        svc.edit("a", v, "a text", "a2", "why")

    def test_the_mastery_score(self):
        spec = {"": "r", "p": "p", "p/c1": "c1", "p/c1/l1": "l", "p/c1/l2": "l",
                "p/c2": "c2", "p/c2/l1": "l", "p/c2/l2": "l"}
        d = make_store(spec, qualify={"mastery_alpha": 0.5, "mastery_target": 0.75})
        svc = service(d)
        read_all(svc, ["p/c1", "p/c2"])
        v = descend(svc, "p")["version"]
        with self.assertRaisesRegex(Refused, "0.50 of the subtree"):
            svc.edit("p", v, "p", "p2", "why")
        read_all(svc, ["p/c1/l1", "p/c1/l2", "p/c2/l1", "p/c2/l2"])
        svc.edit("p", v, "p", "p2", "why")


class Creating(unittest.TestCase):
    def setUp(self):
        self.d = make_store(TREE, limits={"max_children": 3, "max_chars": 50, "max_depth": 4})
        self.svc = service(self.d)
        descend(self.svc, "a")

    def test_create_makes_a_node_and_a_commit(self):
        self.svc.create("a/z", "z text", [], "add z")
        self.assertEqual(log(self.d)[0], "add z")
        self.assertEqual(descend(self.svc, "a")["children"], ["a/x", "a/y", "a/z"])

    def test_bad_or_taken_names_are_refused(self):
        with self.assertRaisesRegex(Refused, "already exists"):
            self.svc.create("a/x", "t", [], "why")
        with self.assertRaisesRegex(Refused, "not a node name"):
            self.svc.create("a/Big Name", "t", [], "why")
        with self.assertRaisesRegex(Refused, "no parent"):
            self.svc.create("nope/z", "t", [], "why")

    def test_a_sibling_to_take_must_be_a_child_of_the_parent(self):
        with self.assertRaisesRegex(Refused, "b is not a child of a"):
            self.svc.create("a/g", "t", ["b"], "why")

    def test_taking_siblings_moves_them_under_the_new_node(self):
        read_all(self.svc, ["a/x", "a/y"])
        self.svc.create("a/g", "group", ["x", "y"], "group x and y")
        self.assertEqual(descend(self.svc, "a/g")["children"], ["a/g/x", "a/g/y"])
        self.assertEqual(status(self.d), "")

    def test_too_many_children_is_refused(self):
        self.svc.create("a/z", "z", [], "why")
        with self.assertRaisesRegex(Refused, "a would have 4 children"):
            self.svc.create("a/w", "w", [], "why")

    def test_too_much_text_is_refused(self):
        with self.assertRaisesRegex(Refused, "characters"):
            self.svc.create("a/z", "z" * 51, [], "why")

    def test_too_deep_is_refused(self):
        descend(self.svc, "a/x")
        self.svc.create("a/x/p", "p", [], "why")
        descend(self.svc, "a/x/p")
        with self.assertRaisesRegex(Refused, "5 levels deep; the most is 4"):
            self.svc.create("a/x/p/q", "q", [], "why")

    def test_the_parent_must_be_qualified(self):
        d = make_store(TREE, qualify={"window": 1})
        svc = service(d)
        descend(svc, "a")
        with self.assertRaisesRegex(Refused, "not yet read: a/x, a/y"):
            svc.create("a/z", "z", [], "why")


class Balance(unittest.TestCase):
    def test_a_chain_of_five_is_too_deep(self):
        d = make_store(chain(4))
        svc = service(d)
        descend(svc, "c0/c1/c2/c3")
        with self.assertRaisesRegex(Refused, "the subtree at c0 would hold 5 nodes 5 levels deep"):
            svc.create("c0/c1/c2/c3/c4", "t", [], "why")

    def test_an_unhealthy_subtree_takes_no_new_nodes(self):
        wide = chain(5) | {f"leaf{i}": "leaf" for i in range(9)}
        d = make_store(wide, limits={"branching": 1.5, "slack": 0, "max_children": 12})
        svc = service(d)
        descend(svc, "c0")
        with self.assertRaisesRegex(Refused, "the subtree at c0 is too deep for its size"):
            svc.create("c0/side", "t", [], "why")
        descend(svc, "")
        svc.create("elsewhere", "t", [], "outside the unhealthy subtree")

    def test_an_unhealthy_subtree_may_heal_but_not_worsen(self):
        d = make_store(chain(5))
        svc = service(d)
        descend(svc, "c0/c1/c2/c3/c4")
        svc.move("c0/c1/c2/c3/c4", "c0/c1/c2/c3/c4-renamed", "a rename changes nothing")
        with self.assertRaisesRegex(Refused, "the subtree at c0 is too deep for its size"):
            descend(svc, "")
            svc.create("c0/c1/c2/c3/c4-renamed/deeper", "t", [], "worse")
        svc.move("c0/c1/c2/c3/c4-renamed", "c4", "heal by moving to the top")
        c3 = descend(svc, "c0/c1/c2/c3")
        svc.delete("c0/c1/c2/c3", c3["version"], "flatten")


class Deleting(unittest.TestCase):
    def setUp(self):
        self.d = make_store(TREE | {"b/x": "other x"}, limits={"max_children": 3})
        self.svc = service(self.d)

    def test_the_root_cannot_be_deleted(self):
        v = descend(self.svc, "")["version"]
        with self.assertRaisesRegex(Refused, "root cannot be deleted"):
            self.svc.delete("", v, "why")

    def test_children_rise_and_the_journal_goes_to_the_parent(self):
        read_all(self.svc, ["a/x", "a/y"])
        v = descend(self.svc, "a")["version"]
        self.svc.delete("a", v, "flatten a")
        self.assertEqual(descend(self.svc, "")["children"], ["b", "x", "y"])
        self.assertIn("visit", self.svc.read_journal(""))
        self.assertEqual(status(self.d), "")

    def test_a_name_clash_is_refused(self):
        d = make_store({"": "r", "p": "p", "p/q": "q", "q": "top q"})
        svc = service(d)
        read_all(svc, ["p/q"])
        v = descend(svc, "p")["version"]
        with self.assertRaisesRegex(Refused, "already has a child by that name"):
            svc.delete("p", v, "why")

    def test_too_many_children_for_the_parent_is_refused(self):
        d = make_store({"": "r", "p": "p", "p/a": "a", "p/b": "b", "p/c": "c", "q": "q"},
                       limits={"max_children": 3})
        svc = service(d)
        read_all(svc, ["p/a", "p/b", "p/c"])
        v = descend(svc, "p")["version"]
        with self.assertRaisesRegex(Refused, "the root would have 4 children"):
            svc.delete("p", v, "why")

    def test_parent_text_needs_the_parent_version(self):
        read_all(self.svc, ["a/x", "a/y"])
        v = descend(self.svc, "a")["version"]
        with self.assertRaisesRegex(Refused, "parent_version"):
            self.svc.delete("a", v, "why", parent_text="new root", parent_version="stale")
        rv = descend(self.svc, "")["version"]
        v = descend(self.svc, "a")["version"]
        self.svc.delete("a", v, "why", parent_text="new root", parent_version=rv)
        self.assertEqual(descend(self.svc, "")["text"], "new root")

    def test_the_lifted_children_must_have_been_read(self):
        d = make_store(TREE, qualify={"window": 1})
        svc = service(d)
        v = descend(svc, "a")["version"]
        with self.assertRaisesRegex(Refused, "not yet read"):
            svc.delete("a", v, "why")


class Moving(unittest.TestCase):
    def setUp(self):
        self.d = make_store(TREE, limits={"max_children": 3})
        self.svc = service(self.d)
        read_all(self.svc, ["a/x", "a/y", "b"])

    def test_a_rename_and_a_move_carry_the_journal(self):
        self.svc.move("a/x", "a/ex", "rename")
        self.svc.move("a/ex", "b/ex", "move")
        self.assertEqual(descend(self.svc, "b")["children"], ["b/ex"])
        self.assertIn("visit", self.svc.read_journal("b/ex"))
        self.assertEqual(log(self.d)[:2], ["move", "rename"])

    def test_a_node_cannot_move_inside_its_own_branch(self):
        with self.assertRaisesRegex(Refused, "own branch"):
            self.svc.move("a", "a/x/a", "why")

    def test_the_destination_must_exist_and_the_name_be_free(self):
        with self.assertRaisesRegex(Refused, "no new parent"):
            self.svc.move("a/x", "nope/x", "why")
        with self.assertRaisesRegex(Refused, "already exists"):
            self.svc.move("a/x", "a/y", "why")

    def test_a_full_destination_is_refused(self):
        descend(self.svc, "")
        self.svc.create("c", "c", [], "third child")
        with self.assertRaisesRegex(Refused, "the root would have 4 children"):
            self.svc.move("a/x", "x", "why")

    def test_the_node_must_have_been_read(self):
        fresh = service(self.d)
        descend(fresh, "a")
        with self.assertRaisesRegex(Refused, "a/x"):
            fresh.move("a/x", "a/ex", "why")

    def test_new_text_needs_the_version(self):
        with self.assertRaisesRegex(Refused, "has changed since"):
            self.svc.move("a/x", "a/ex", "why", text="new", version="stale")


if __name__ == "__main__":
    unittest.main()
