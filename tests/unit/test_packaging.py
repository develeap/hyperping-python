"""Packaging invariants: single-sourced version, scripts use declared deps only."""

import ast
import importlib.metadata
import sys
import tomllib
from pathlib import Path

from hyperping._version import __version__

ROOT = Path(__file__).parents[2]


def test_version_is_single_sourced_from_version_module() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert "version" not in project["project"]
    assert "version" in project["project"]["dynamic"]
    assert project["tool"]["hatch"]["version"]["path"] == "src/hyperping/_version.py"


def test_installed_metadata_matches_module_version() -> None:
    assert importlib.metadata.version("hyperping") == __version__


def test_scripts_import_only_declared_or_stdlib_modules() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    allowed = set(sys.stdlib_module_names) | {"hyperping", "httpx2"}
    assert any(dep.startswith("httpx2") for dep in project["project"]["dependencies"])
    for script in (ROOT / "scripts").glob("*.py"):
        for node in ast.walk(ast.parse(script.read_text())):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom) and node.level == 0
                else []
            )
            for name in names:
                assert name.split(".")[0] in allowed, f"{script.name} imports {name}"


def test_security_policy_lists_current_minor() -> None:
    major_minor = ".".join(__version__.split(".")[:2])
    assert f"| {major_minor}.x" in (ROOT / "SECURITY.md").read_text()
