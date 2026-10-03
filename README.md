# bcontext

An MCP server that keeps a project's documentation as one tree of short nodes, and refuses any read
or write that would break the tree's rules.

Agents working on a long project lose track of its documentation in two ways: they read too little
of it before writing, and what they write piles up until nothing can be found. bcontext closes both
routes. Reading is a descent from the root, one node at a time, so an agent always arrives at a
node by way of what sits above it. A write is refused unless the agent has read, at their current
versions, the node, its ancestors and what lies just below it. And every write is held to limits on
a node's length, its number of children, the tree's depth and its balance, so the tree cannot grow
into a heap.

## How it is built

The tree lives in a **store**: a git repository outside any project, holding one folder per node
with its text in `README.md`. Every write is one commit, and its message is the writer's one-line
reason. A write whose commit fails leaves the store exactly as it was; where git has no name and
email set, the server commits as `bcontext`. Each node also keeps a journal of the searches that
passed through it, in a gitignored `.journal` file beside its text, for whoever maintains the tree.

Each agent session starts its own server process over standard input and output, as MCP clients do
for local servers. The processes share nothing in memory: all shared state is in the store, and a
file lock orders their writes. What a session has read, and at which versions, is held by its own
process, because that is what entitles that session, and no other, to write.

A store may have a git remote, and then several machines share one tree. The server fetches before
every write and at the start of every search, and pushes after every commit, never while holding
the store's lock, so a slow remote delays only the call that is waiting on it. A write whose reads
were overtaken by another machine is refused on its stale version, and the writer reads again. When
two machines have written while apart, the server replays this machine's writes on top of the
remote's; it keeps the result only if git finds no node changed on both sides and the combined tree
breaks no limit and leaves no stray folder. Otherwise it puts the store back as it was and takes no
write until a person reconciles the two. A remote that cannot be reached leaves the commit local,
to go out with the next search or write.

Requires Python 3.11 or later and git, on macOS, Linux or Windows.

## Starting a tree

Install the command, with [uv](https://docs.astral.sh/uv/) or pipx:

```bash
uv tool install bcontext
pipx install bcontext
```

Until the first release is on PyPI, install it from the repository instead:

```bash
uv tool install git+https://github.com/landonjudkins/bcontext
```

Make a store holding only a root, and, if the tree should follow you across machines, give it an
empty git repository as its remote:

```bash
bcontext init ~/.bcontext/myproject --text "What this project is, and where to look first."
bcontext remote ~/.bcontext/myproject git@github.com:you/myproject-docs.git
```

On another machine, take a copy of it instead:

```bash
bcontext clone git@github.com:you/myproject-docs.git ~/.bcontext/myproject
```

Register the server in the project's `.mcp.json`. A desktop client may not see your shell's `PATH`,
so give the command's full path, which `which bcontext` prints:

```json
{
  "mcpServers": {
    "bcontext": {
      "command": "/Users/you/.local/bin/bcontext",
      "args": ["serve", "--store", "/Users/you/.bcontext/myproject"]
    }
  }
}
```

From then on the tree is written only through the server. Its instructions tell an agent how to
read and write, so the project needs to say no more than that its documentation starts at `read("")`.

An existing folder-per-node tree, each folder holding a `README.md`, can be brought in whole instead
of starting from a root:

```bash
bcontext import docs/ ~/.bcontext/myproject [--drop REGEX] [--config FILE]
```

Import and clone print any limit the store already breaks. Those are the only ways one can enter,
since the server refuses every write that would make a broken limit worse.

## The tools

| Tool | What it does |
|---|---|
| `read` | Reads one node whole, stating what you are looking for and what the last node gave you. A node opens once its parent has been read in the same search, or once everything above it is still at the version this session last read, so a new search re-reads only what changed. The reply says when the node is nearly full or would refuse a new child. |
| `finish` | Ends a search with a verdict on the last node read. |
| `edit` | Replaces one passage of a node's text, matched with any run of spaces and line breaks counting as the same; with no passage given, replaces the whole text. |
| `create` | Makes a new node, optionally taking some of its new siblings as its children. |
| `delete` | Removes a node; its children move up to its parent. |
| `move` | Moves or renames a node with everything below it. |
| `history` | A node's recent edits, newest first, each with its reason and the change it made; open once the node has been read at its current version. |
| `read_journal`, `clear_journal` | Read or clear the record of searches that passed through a node. |

Every write takes a one-line reason, which becomes its commit message.

## Settings

A store's `bcontext.toml` holds its rules, and the server refuses to start on one it cannot read,
naming the setting. These are the defaults:

```toml
[limits]
max_children = 6        # children per node
max_chars = 6000        # characters per node
max_depth = 8           # levels below the root
branching = 2.5         # with slack, how deep a subtree of a given size may be
slack = 1
reason_chars = 100      # length of a search's reason or a write's why

[qualify]
stale = true            # refuse a write when something below was read at an older version
window = 1              # levels below a node that must be read before writing it
catch_up = 2            # levels below that changed since the node was last written, and must be read
mastery_alpha = 0.0     # an optional score of how much of the subtree was read
mastery_target = 0.0
```

It can also refuse text patterns anywhere but in named branches:

```toml
[[refuse]]
pattern = '(^|[^0-9])20[0-9]{2}-[01][0-9]-[0-3][0-9]([^0-9]|$)'
message = "a date belongs in the plan, not in the documentation"
except_under = ["plan"]
```

## Working on bcontext

```bash
git clone https://github.com/landonjudkins/bcontext.git
cd bcontext
python3 -m venv .venv
.venv/bin/pip install -e .
cd tests && ../.venv/bin/python -m unittest discover -s .
```

[RELEASING.md](RELEASING.md) says how a version reaches PyPI.

## License

MIT.
