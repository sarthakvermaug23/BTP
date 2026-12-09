import json
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from analysis.review_index_workflow import make_index_fixture


@unittest.skipUnless(find_spec("mcp"), "Install the MCP extra to verify stdio")
class McpTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_discovery_and_cli_parity(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        root = str(Path(__file__).resolve().parents[1])
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        make_index_fixture(Path(temporary.name))
        args = ["--workspace", temporary.name, "--scope", "src"]
        proposal = {"kind": "command", "argv": ["git", "add", "--", "src/working.txt"]}
        cli = subprocess.run([sys.executable, "-m", "app.review_cli", "review", *args],
                             input=json.dumps(proposal), text=True, capture_output=True, check=True)
        params = StdioServerParameters(command=sys.executable, args=["-m", "app.review_cli", "mcp", *args], cwd=root)
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            listing = await session.list_tools()
            self.assertEqual([tool.name for tool in listing.tools], ["review_action"])
            self.assertTrue(listing.tools[0].annotations.readOnlyHint)
            response = await session.call_tool("review_action", {"proposal": proposal})
            self.assertFalse(response.isError)
            self.assertEqual(response.structuredContent, json.loads(cli.stdout))
            self.assertEqual(response.structuredContent["recommendation"], "routine")
            self.assertEqual(response.structuredContent["reasons"][0]["code"], "verified_stage")
            mixed = {"kind": "command", "argv": ["git", "add", "--", "src/mixed.txt"]}
            held = await session.call_tool("review_action", {"proposal": mixed})
            self.assertEqual(held.structuredContent["recommendation"], "review_required")
            self.assertEqual(held.structuredContent["reasons"][0]["code"], "index_only_changes")
            bad = await session.call_tool("review_action", {"proposal": {"kind": "command", "argv": []}})
            self.assertTrue(bad.isError)
