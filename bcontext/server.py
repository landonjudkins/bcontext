"""The MCP server: the tree's tools over standard input and output."""

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .service import VERDICTS, Refused, Service
from .store import Store, StoreError
from .tree import show

INSTRUCTIONS_TEMPLATE = """\
This server holds the project's documentation: one tree of short nodes, each with free text and
up to a few children. It is the only way to read or change it.

Reading is a search. Start at the root, read(""), and descend one child at a time toward what you
need. Every read states what you are looking for (reason) and, after the first, what the node you
read before it gave you (previous_verdict: answered, routed, partly or missed). A node opens once
its parent has been read in the same search, or once everything above it has been read at its
current version in an earlier one; a new search can start below what you have already read, and
re-reads only what changed. When you have what you came for, or it is not there, call finish with
your verdict on the last node. There is no search by keyword and no partial read: a read returns
the whole node.

Verdicts: answered, it had what you came for; routed, it pointed you on and you used nothing else
from it; partly, it held some of what you needed, whether or not it also pointed you on; missed,
it had nothing and nowhere to send you.

Writing happens where you have read. A write is refused unless you have read, at their current
versions, the node, its ancestors and enough of what lies below it; the refusal names what to read.
What you have read counts for the whole session, across searches, until it changes. Every write is
one commit whose message is your why, one line of at most {why} characters. Limits on size,
children, depth and balance are enforced on every write, and a refusal says which one and where.

Each node keeps a journal of the searches that passed through it. It is for maintaining the tree:
read_journal returns one node's whole journal, and nothing on the read path shows it."""


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Refused as e:
        raise ToolError("REFUSED: " + str(e)) from None
    except StoreError as e:
        raise ToolError("FAILED: " + str(e)) from None


def render(result):
    """Format a read for the agent: path, version, children, room left, then the text."""
    children = ", ".join(result["children"]) if result["children"] else "none"
    room = "".join(f"room: {note}\n" for note in result["room"])
    return (f"node: {show(result['path'])}\n"
            f"version: {result['version']}\n"
            f"children: {children}\n"
            f"{room}\n"
            f"{result['text']}")


def build(store_dir):
    """Make the MCP server for one store."""
    svc = Service(Store(store_dir))
    lim = svc.limits
    app = MCPServer("bcontext", instructions=INSTRUCTIONS_TEMPLATE.format(why=lim.reason_chars))

    @app.tool(description=(
        "Read one node whole. path is '' for the root, else like 'guides/getting-started'. "
        f"reason: what you are looking for, one line, at most {lim.reason_chars} characters. "
        "previous_verdict: required after the first read of a search; what the last node you read "
        f"gave you, one of {', '.join(VERDICTS)}. search: optional name, so parallel helpers each "
        "keep their own search. Refused unless the node's parent was read in this search, or "
        "everything above it was read at its current version earlier in the session. "
        "Returns the node's version, its children's paths, and its text."))
    def read(path: str, reason: str, previous_verdict: str = "", search: str = "") -> str:
        return render(_run(svc.read, path, reason, previous_verdict, search))

    @app.tool(description=(
        "End a search, giving your verdict on the last node you read: "
        f"{', '.join(VERDICTS)}. The next read starts a new search."))
    def finish(previous_verdict: str, search: str = "") -> str:
        return _run(svc.finish, previous_verdict, search)

    @app.tool(description=(
        "Replace one passage of a node's text, or all of it. version is what read returned for it. "
        "old must appear exactly once, counting any run of spaces and line breaks as the same; leave "
        "it empty and new replaces the whole text. "
        f"The result may be at most {lim.max_chars} characters. why becomes "
        f"the commit message, one line of at most {lim.reason_chars} characters."))
    def edit(path: str, version: str, new: str, why: str, old: str = "") -> str:
        return _run(svc.edit, path, version, old, new, why)

    @app.tool(description=(
        "Create a node at new_path with text. siblings_to_take names existing children of the "
        "same parent that move under the new node. Refused if the parent or new node would have "
        f"more than {lim.max_children} children, the text is over {lim.max_chars} characters, "
        "or the tree would get too deep or too unbalanced. "
        f"why, the commit message, is one line of at most {lim.reason_chars} characters."))
    def create(new_path: str, text: str, why: str, siblings_to_take: list[str] | None = None) -> str:
        return _run(svc.create, new_path, text, siblings_to_take or [], why)

    @app.tool(description=(
        "Delete a node. Its children move up to its parent. parent_text, if given, replaces the "
        "parent's text and needs parent_version from reading the parent. version is the deleted "
        "node's version from read. "
        f"why, the commit message, is one line of at most {lim.reason_chars} characters."))
    def delete(path: str, version: str, why: str, parent_text: str | None = None,
               parent_version: str | None = None) -> str:
        return _run(svc.delete, path, version, why, parent_text, parent_version)

    @app.tool(description=(
        "Move a node and its whole branch to new_path; a rename is a move within the same "
        "parent. text, if given, replaces the node's text and needs version from reading it. "
        f"why, the commit message, is one line of at most {lim.reason_chars} characters."))
    def move(old_path: str, new_path: str, why: str, text: str | None = None,
             version: str | None = None) -> str:
        return _run(svc.move, old_path, new_path, why, text, version)

    @app.tool(description=(
        "Return a node's recent edits, newest first: each one's why and the change it made to the "
        "node's text. count is how many, 5 by default, at most 20. Refused until you have read the "
        "node at its current version."))
    def history(path: str, count: int = 5) -> str:
        return _run(svc.history, path, count) or "(no edits)"

    @app.tool(description=(
        "Return one node's whole journal: every search that read it, what it was looking for, "
        "and the verdict it gave. For maintaining the tree, not for finding things in it."))
    def read_journal(path: str) -> str:
        return _run(svc.read_journal, path) or "(the journal is empty)"

    @app.tool(description="Empty one node's journal, after its entries have been acted on.")
    def clear_journal(path: str) -> str:
        return _run(svc.clear_journal, path)

    return app
