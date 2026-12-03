"""The local server and its page. `serve()` is what `dome-copilot serve` calls."""

from .app import create_app, serve

__all__ = ["create_app", "serve"]
