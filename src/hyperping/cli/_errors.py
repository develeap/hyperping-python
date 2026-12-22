"""Turn SDK errors into clean CLI messages and exit codes."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import ParamSpec, TypeVar

import typer

from hyperping.cli._output import print_error
from hyperping.exceptions import HyperpingAPIError

P = ParamSpec("P")
R = TypeVar("R")


def handle_api_errors(func: Callable[P, R]) -> Callable[P, R]:
    """Print SDK errors to stderr and exit 1 instead of raising a traceback.

    Transport failures (timeouts, connection errors, open circuit breaker) are
    already wrapped in ``HyperpingAPIError`` by the client.
    """

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except HyperpingAPIError as exc:
            print_error(str(exc))
            raise typer.Exit(code=1) from exc

    return wrapper
