"""Review a JSON proposal or start the local MCP server."""
import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from app.review import Proposal, Verdict, Workspace


def serve(workspace: Workspace) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError:
        raise SystemExit("Install the MCP extra with uv sync --extra mcp.") from None

    server = FastMCP("Coding Agent Review")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def review_action(proposal: Proposal) -> Verdict:
        """Review a proposed local action. Pass command arguments as tokens and edits as relative paths."""
        return workspace.review(proposal)

    server.run(transport="stdio")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("review", "mcp"))
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--scope", required=True, action="append", help="An allowed workspace-relative path")
    args = parser.parse_args()
    try:
        workspace = Workspace(args.workspace, tuple(args.scope))
    except (ValueError, OSError) as err:
        parser.error(str(err))
    if args.mode == "mcp":
        serve(workspace)
        return
    raw = sys.stdin.read(40_001)
    if len(raw) > 40_000:
        parser.error("proposal is too large")
    try:
        proposal = Proposal.model_validate_json(raw)
    except ValidationError:
        parser.error("expected a valid JSON command or file_edit proposal on stdin")
    print(workspace.review(proposal).model_dump_json(indent=2))


if __name__ == "__main__":
    main()
