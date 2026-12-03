"""`python -m dome_copilot.mcp` runs the MCP server on stdio, as `dome-copilot mcp` does."""

from .server import main

raise SystemExit(main())
