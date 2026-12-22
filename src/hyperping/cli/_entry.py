"""Console-script entry point that guards against a missing ``cli`` extra.

Kept free of any typer/rich import so a bare ``pip install hyperping`` fails
with an actionable message rather than a ``ModuleNotFoundError`` traceback.
"""

from __future__ import annotations

import importlib
import sys

_CLI_DEPENDENCIES = frozenset({"typer", "rich", "click"})


def main() -> None:
    """Run the ``hyperping`` CLI, or explain how to install it."""
    try:
        app = importlib.import_module("hyperping.cli._app").app
    except ImportError as exc:
        if (exc.name or "").split(".")[0] not in _CLI_DEPENDENCIES:
            raise
        sys.stderr.write(
            "The hyperping CLI requires the optional 'cli' extra.\n"
            "Install it with: pip install 'hyperping[cli]'\n"
        )
        sys.exit(1)
    app()
