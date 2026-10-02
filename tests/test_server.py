import asyncio
import unittest

from mcp import Client

from bcontext.server import build

from helpers import make_store, status

TREE = {"": "root", "a": "a text", "a/x": "x text", "b": "b text"}


def text_of(result):
    return "".join(getattr(c, "text", "") for c in result.content)


class OverMCP(unittest.TestCase):
    def test_a_search_an_edit_and_a_refusal(self):
        d = make_store(TREE)

        async def run():
            async with Client(build(d)) as client:
                tools = sorted(t.name for t in (await client.list_tools()).tools)
                self.assertEqual(tools, ["clear_journal", "create", "delete", "edit", "finish",
                                         "history", "move", "read", "read_journal"])
                refused = await client.call_tool("read", {"path": "a/x", "reason": "x?"})
                self.assertTrue(refused.is_error)
                self.assertIn("REFUSED: read the root first", text_of(refused))
                root = await client.call_tool("read", {"path": "", "reason": "where is x?"})
                self.assertIn("children: a, b", text_of(root))
                a = await client.call_tool("read", {"path": "a", "reason": "where is x?",
                                                    "previous_verdict": "routed"})
                x = await client.call_tool("read", {"path": "a/x", "reason": "where is x?",
                                                    "previous_verdict": "routed"})
                version = text_of(x).split("version: ")[1].split("\n")[0]
                edited = await client.call_tool("edit", {"path": "a/x", "version": version,
                                                         "old": "x text", "new": "x words",
                                                         "why": "reword x"})
                self.assertFalse(edited.is_error, text_of(edited))
                done = await client.call_tool("finish", {"previous_verdict": "answered"})
                self.assertIn("finished", text_of(done))
                journal = await client.call_tool("read_journal", {"path": "a/x"})
                self.assertIn("answered", text_of(journal))
                self.assertIn("children: a/x", text_of(a))

        asyncio.run(run())
        self.assertEqual(status(d), "")


if __name__ == "__main__":
    unittest.main()
