# Changelog

## Unreleased

- **`bcontext set <store> <setting> <value>`** changes one setting, as a commit, and pushes it.

## 0.1.0 — 2026-12-09

The first release.

- **One tree, held by an MCP server.** A store is a git repository with one folder per node; every
  write is one commit whose message is the writer's reason.
- **Reading is a search.** `read` descends from the root one node at a time, stating what it is
  looking for and what the last node gave it; `finish` ends the search with a verdict. A new search
  can open below anything the session has already read, re-reading only ancestors that changed.
- **Writing happens where you have read.** `edit`, `create`, `delete` and `move` are refused unless
  the session has read the node, its ancestors and what lies just below it at their current
  versions. An edit can replace one passage, matched across line breaks, or the whole text.
- **Limits on every write**: children per node, characters per node, depth, and a balance rule that
  keeps every subtree about as bushy as the settings ask. A read says when its node is nearly full
  or would refuse a new child.
- **Journals and history.** Each node keeps a journal of the searches that passed through it, for
  whoever maintains the tree; `history` returns a node's recent edits with their reasons.
- **Several machines, one tree.** A store with a git remote fetches at the start of every search and
  before every write, and pushes after; writes made apart are replayed onto each other when no node
  changed on both sides and no limit breaks, and are otherwise left for a person.
- **Commands**: `init`, `import`, `clone`, `remote` and `serve`; settings in each store's
  `bcontext.toml`, checked setting by setting.
- Runs on macOS, Linux and Windows, on Python 3.11 and later.
