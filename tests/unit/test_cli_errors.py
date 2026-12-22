"""SDK errors must surface as clean messages and exit code 1, never tracebacks."""

from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from hyperping._version import __version__
from hyperping.cli._app import app
from hyperping.exceptions import HyperpingAPIError, HyperpingAuthError

runner = CliRunner()

# (module patched for get_client, argv after the global options)
COMMANDS = [
    ("_monitors", ["monitor", "list"]),
    ("_monitors", ["monitor", "get", "mon_1"]),
    ("_monitors", ["monitor", "pause", "mon_1"]),
    ("_monitors", ["monitor", "resume", "mon_1"]),
    ("_incidents", ["incident", "list"]),
    (
        "_incidents",
        ["incident", "create", "--title", "t", "--text", "x", "--statuspage", "sp"],
    ),
    ("_incidents", ["incident", "resolve", "inc_1"]),
    ("_statuspages", ["statuspage", "show", "sp_1"]),
    ("_statuspages", ["statuspage", "subscribers", "sp_1"]),
    ("_tenant", ["tenant", "onboard", "Acme"]),
]


@pytest.mark.parametrize(("module", "argv"), COMMANDS, ids=[" ".join(c[1]) for c in COMMANDS])
@pytest.mark.parametrize(
    "error",
    [HyperpingAPIError("boom", status_code=500), HyperpingAuthError("nope", status_code=401)],
)
def test_api_error_exits_cleanly(module: str, argv: list[str], error: HyperpingAPIError) -> None:
    client = MagicMock()
    client.configure_mock(**{
        name: MagicMock(side_effect=error)
        for name in (
            "list_monitors",
            "get_monitor",
            "pause_monitor",
            "resume_monitor",
            "list_incidents",
            "create_incident",
            "resolve_incident",
            "get_status_page",
            "list_subscribers",
            "create_status_page",
        )
    })
    with patch(f"hyperping.cli.{module}.get_client", return_value=client):
        result = runner.invoke(app, ["--api-key", "sk_test", *argv])
    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert str(error) in result.output


def test_invalid_incident_type_is_a_usage_error() -> None:
    with patch("hyperping.cli._incidents.get_client", return_value=MagicMock()):
        result = runner.invoke(
            app,
            [
                "--api-key", "sk_test", "incident", "create",
                "--title", "t", "--text", "x", "--statuspage", "sp", "--type", "bogus",
            ],
        )  # fmt: skip
    assert result.exit_code == 2
    assert isinstance(result.exception, SystemExit)


def test_help_uses_the_real_command_name() -> None:
    result = runner.invoke(app, ["--help"])
    assert "Usage: hyperping" in result.output
    assert "hyp " not in result.output.replace("hyperping", "")


def test_version_output_uses_the_real_command_name() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.output.strip() == f"hyperping {__version__}"
