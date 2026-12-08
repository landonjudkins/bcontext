"""The tree in memory, and the limits it is judged by."""

import hashlib
import itertools
import re

NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
TEXT_FILE = "README.md"
JOURNAL_FILE = ".journal"

_keys = itertools.count(1)


def version_of(text):
    """A node's version: the git blob hash of its text."""
    data = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def split(path):
    return [p for p in path.strip("/").split("/") if p]


def join(parts):
    return "/".join(parts)


def parent_of(path):
    return join(split(path)[:-1])


def name_of(path):
    parts = split(path)
    return parts[-1] if parts else ""


def show(path):
    return path if path else "the root"


class Node:
    """One node: its name, text, parent and children."""
    __slots__ = ("key", "name", "text", "parent", "children")

    def __init__(self, name, text, key=None):
        self.key = key if key is not None else next(_keys)
        self.name = name
        self.text = text
        self.parent = None
        self.children = {}

    @property
    def path(self):
        parts = []
        node = self
        while node.parent is not None:
            parts.append(node.name)
            node = node.parent
        return join(reversed(parts))

    @property
    def version(self):
        return version_of(self.text)

    def add(self, child):
        child.parent = self
        self.children[child.name] = child
        return child

    def remove(self, name):
        child = self.children.pop(name)
        child.parent = None
        return child

    def sorted_children(self):
        return [self.children[n] for n in sorted(self.children)]

    def ancestors(self):
        out = []
        node = self.parent
        while node is not None:
            out.append(node)
            node = node.parent
        return out

    def depth(self):
        return len(self.ancestors()) + 1

    def walk(self):
        yield self
        for c in self.sorted_children():
            yield from c.walk()

    def below(self, levels=None):
        out = []
        frontier = [self]
        level = 0
        while frontier and (levels is None or level < levels):
            frontier = [c for n in frontier for c in n.sorted_children()]
            out.extend(frontier)
            level += 1
        return out

    def size(self):
        return 1 + sum(c.size() for c in self.children.values())

    def height(self):
        return 1 + max((c.height() for c in self.children.values()), default=0)

    def copy(self):
        twin = Node(self.name, self.text, self.key)
        for c in self.sorted_children():
            twin.add(c.copy())
        return twin


class Tree:
    """A tree of nodes from its root."""
    def __init__(self, root):
        self.root = root

    def find(self, path):
        node = self.root
        for part in split(path):
            node = node.children.get(part)
            if node is None:
                return None
        return node

    def copy(self):
        return Tree(self.root.copy())

    def nodes(self):
        return list(self.root.walk())


def shallowest(n, branching):
    """The fewest levels that can hold n nodes when each has branching children."""
    levels, holds = 1, 1.0
    while holds < n - 1e-9:
        levels += 1
        holds = (branching ** levels - 1) / (branching - 1)
    return levels


def allowed_height(n, limits):
    """How many levels deep a subtree of n nodes may be."""
    return shallowest(n, limits.branching) + limits.slack


def violations(tree, limits):
    """Every broken limit in the tree, keyed by kind and node, with how far it is broken."""
    found = {}
    for node in tree.nodes():
        kids = len(node.children)
        if kids > limits.max_children:
            found[("children", node.key)] = kids
        chars = len(node.text)
        if chars > limits.max_chars:
            found[("characters", node.key)] = chars
        depth = node.depth()
        if depth > limits.max_depth:
            found[("depth", node.key)] = depth
        size, height = node.size(), node.height()
        allowed = allowed_height(size, limits)
        if height > allowed:
            found[("balance", node.key)] = height - allowed
    return found


def describe(kind, node, limits):
    where = show(node.path)
    if kind == "children":
        return f"{where} would have {len(node.children)} children; the most is {limits.max_children}"
    if kind == "characters":
        return f"{where} would be {len(node.text)} characters; the most is {limits.max_chars}"
    if kind == "depth":
        return f"{where} would be {node.depth()} levels deep; the most is {limits.max_depth}"
    size, height = node.size(), node.height()
    return (f"the subtree at {where} would hold {size} nodes {height} levels deep; "
            f"{size} nodes may be at most {allowed_height(size, limits)} levels deep")


def worsened(before, after, limits):
    """Descriptions of each limit a change breaks more than before, matching nodes by identity."""
    old = violations(before, limits)
    new = violations(after, limits)
    by_key = {n.key: n for n in after.nodes()}
    out = []
    for (kind, key), amount in sorted(new.items(), key=lambda kv: (kv[0][0], by_key[kv[0][1]].path)):
        if amount > old.get((kind, key), 0):
            out.append(describe(kind, by_key[key], limits))
    return out


def worsened_between(before, after, limits):
    """Descriptions of each limit a change breaks more than before, matching nodes by path."""
    def by_path(tree):
        nodes = {n.key: n for n in tree.nodes()}
        return {(kind, nodes[key].path): (amount, nodes[key])
                for (kind, key), amount in violations(tree, limits).items()}
    old = by_path(before)
    return [describe(kind, node, limits)
            for (kind, path), (amount, node) in sorted(by_path(after).items(), key=lambda kv: kv[0])
            if amount > old.get((kind, path), (0, None))[0]]


def unhealthy_keys(tree, limits):
    return {key for kind, key in violations(tree, limits) if kind == "balance"}
