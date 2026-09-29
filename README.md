# bcontext

An MCP server that owns one documentation tree and refuses any read or write that would break its
rules. The tree is a store: a git repository, outside any project, holding one folder per node with
its text in `README.md`. Every write is one commit. Each node's journal of visits is a gitignored
`.journal` file beside its text.

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Use

```bash
.venv/bin/bcontext import <folder-per-node tree> <new store> [--drop REGEX] [--config FILE]
.venv/bin/bcontext remote <store> <git url>
.venv/bin/bcontext clone <git url> <new store>
.venv/bin/bcontext serve --store <store>
```

Import and clone print any limit the store already breaks; the server refuses every write that
would make one worse, so those are the only two ways one can enter. A read reports when its node is
nearly full or would refuse a new child.

A store with a remote stays in step with it: the server pulls before every write and at the start
of every search, and pushes after every commit. A write whose reads were overtaken by another
machine is refused on its stale version. A store that has diverged from its remote takes no write
until it is reconciled by hand; an unreachable remote leaves the commit local, to go out with the
next push.

A project registers the server in its `.mcp.json`:

```json
{"mcpServers": {"bcontext": {"command": "/path/to/bcontext/.venv/bin/bcontext",
                             "args": ["serve", "--store", "/path/to/store"]}}}
```

The store's `bcontext.toml` holds its limits, the rules on who may write, and any text patterns it
refuses. Without one, the defaults in `bcontext/config.py` apply.

## Test

```bash
cd tests && ../.venv/bin/python -m unittest discover -s .
```
