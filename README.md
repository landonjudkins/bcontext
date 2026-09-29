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
.venv/bin/bcontext check <store>
.venv/bin/bcontext serve --store <store>
```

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
