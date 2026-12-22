"""Tests for the console-script guard that runs when the cli extra is missing."""

import importlib
import sys

import pytest

from hyperping.cli import _entry


def _block_typer(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [m for m in sys.modules if m == "typer" or m.startswith("hyperping.cli._")]:
        if name != "hyperping.cli._entry":
            monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "typer", None)


def test_missing_typer_prints_install_hint_and_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _block_typer(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        _entry.main()
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "pip install 'hyperping[cli]'" in err
    assert "Traceback" not in err


def test_unrelated_import_error_is_not_masked(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_name: str) -> object:
        raise ModuleNotFoundError("No module named 'something_else'", name="something_else")

    monkeypatch.setattr(importlib, "import_module", boom)
    with pytest.raises(ModuleNotFoundError):
        _entry.main()


def test_main_runs_the_app_when_cli_extra_is_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hyperping.cli._app as app_module

    called: list[bool] = []
    monkeypatch.setattr(app_module, "app", lambda: called.append(True))
    _entry.main()
    assert called == [True]


def test_console_script_points_at_the_guard() -> None:
    import tomllib
    from pathlib import Path

    pyproject = Path(__file__).parents[2] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text())["project"]["scripts"]
    assert scripts["hyperping"] == "hyperping.cli._entry:main"
