"""The error a tool raises for a fault it expected. The client shows the message to the model.

It is the SDK's own `ToolError` when the `mcp` package is installed, so the tools can be tested
and imported without it.
"""

try:
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # The tools still work, for tests and for the command line.

    class ToolError(Exception):  # type: ignore[no-redef]
        """A tool fault with a plain sentence for the model and the person."""


__all__ = ["ToolError"]
