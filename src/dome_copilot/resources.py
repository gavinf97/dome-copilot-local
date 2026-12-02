"""Files that ship inside the package: the vendored prompts, the schema and the prices.

They are read through importlib.resources, so the same code finds them in a source checkout, an
installed wheel and a frozen app.
"""

from importlib.resources import files
from importlib.resources.abc import Traversable


def data(*parts: str) -> Traversable:
    return files("dome_copilot").joinpath(*parts)
