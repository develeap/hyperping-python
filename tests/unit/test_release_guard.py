"""Tests for scripts/check_release_tag.py, the publish workflow's release guard."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_release_tag.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_release_tag", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_release_tag"] = module
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _commit(repo: Path, version: str, msg: str) -> None:
    (repo / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    _git(repo, "add", "pyproject.toml")
    _git(repo, "commit", "-q", "-m", msg)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    _commit(tmp_path, "1.2.3", "release")
    return tmp_path


def _run(repo: Path, tag: str, main_ref: str = "main") -> int:
    return _load().main(["--tag", tag, "--main-ref", main_ref, "--repo", str(repo)])


def test_matching_tag_on_main_passes(repo: Path) -> None:
    _git(repo, "tag", "v1.2.3")
    assert _run(repo, "v1.2.3") == 0


def test_tag_version_mismatch_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _git(repo, "tag", "v1.9.0")
    assert _run(repo, "v1.9.0") == 1
    assert "1.2.3" in capsys.readouterr().err


def test_tag_without_v_prefix_fails(repo: Path) -> None:
    _git(repo, "tag", "1.2.3")
    assert _run(repo, "1.2.3") == 1


def test_tag_commit_not_on_main_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "1.3.0", "unmerged")
    _git(repo, "tag", "v1.3.0")
    _git(repo, "checkout", "-q", "main")
    assert _run(repo, "v1.3.0") == 1
    assert "main" in capsys.readouterr().err


def test_tag_version_read_from_tagged_commit_not_checkout(repo: Path) -> None:
    _git(repo, "tag", "v1.2.3")
    _commit(repo, "1.3.0", "bump")
    assert _run(repo, "v1.2.3") == 0


def test_missing_main_ref_fails(repo: Path) -> None:
    _git(repo, "tag", "v1.2.3")
    assert _run(repo, "v1.2.3", main_ref="origin/main") == 1


def test_prerelease_tag_must_match_literally(repo: Path) -> None:
    _commit(repo, "1.3.0-rc1", "rc")
    _git(repo, "tag", "v1.3.0-rc1")
    assert _run(repo, "v1.3.0-rc1") == 0
    _git(repo, "tag", "v1.3.0-rc2")
    assert _run(repo, "v1.3.0-rc2") == 1


def _commit_dynamic(repo: Path, version: str, pyproject: str | None = None) -> None:
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "_version.py").write_text(f'__version__ = "{version}"\n')
    (repo / "pyproject.toml").write_text(
        pyproject
        or '[project]\nname = "x"\ndynamic = ["version"]\n'
        '[tool.hatch.version]\npath = "src/_version.py"\n'
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "dynamic")


def test_dynamic_version_match_passes(repo: Path) -> None:
    _commit_dynamic(repo, "2.0.0")
    _git(repo, "tag", "v2.0.0")
    assert _run(repo, "v2.0.0") == 0


def test_dynamic_version_mismatch_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _commit_dynamic(repo, "2.0.0")
    _git(repo, "tag", "v1.9.0")
    assert _run(repo, "v1.9.0") == 1
    assert "2.0.0" in capsys.readouterr().err


def test_dynamic_version_read_from_tagged_commit(repo: Path) -> None:
    _commit_dynamic(repo, "2.0.0")
    _git(repo, "tag", "v2.0.0")
    _commit_dynamic(repo, "2.1.0")
    assert _run(repo, "v2.0.0") == 0


def test_dynamic_version_file_missing_is_a_problem(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _commit_dynamic(repo, "2.0.0", '[project]\nname = "x"\ndynamic = ["version"]\n')
    _git(repo, "tag", "v2.0.0")
    assert _run(repo, "v2.0.0") == 1
    assert "release guard:" in capsys.readouterr().err


def test_dynamic_version_unparseable_is_a_problem(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _commit_dynamic(repo, "2.0.0")
    (repo / "src" / "_version.py").write_text("x = 1\n")
    _git(repo, "commit", "-qam", "break")
    _git(repo, "tag", "v2.0.0")
    assert _run(repo, "v2.0.0") == 1
    assert "release guard:" in capsys.readouterr().err


@pytest.mark.parametrize("body", ["not [valid toml", "[tool]\nx = 1\n"])
def test_malformed_pyproject_reports_problem_not_traceback(
    repo: Path, capsys: pytest.CaptureFixture[str], body: str
) -> None:
    (repo / "pyproject.toml").write_text(body)
    _git(repo, "commit", "-qam", "bad")
    _git(repo, "tag", "v1.2.3")
    assert _run(repo, "v1.2.3") == 1
    assert "release guard:" in capsys.readouterr().err


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def test_publish_workflow_runs_guard_before_building() -> None:
    text = (WORKFLOWS / "publish.yml").read_text()
    assert "scripts/check_release_tag.py" in text
    assert "fetch-depth: 0" in text
    assert text.index("check_release_tag.py") < text.index("uv sync")


def test_publish_workflow_uses_locked_environment() -> None:
    text = (WORKFLOWS / "publish.yml").read_text()
    assert "uv sync --locked" in text
    assert "uv run pip-audit" not in text
    assert "uv run pytest" not in text


def test_ci_tests_lowest_direct_dependencies() -> None:
    assert "--resolution lowest-direct" in (WORKFLOWS / "ci.yml").read_text()


def test_dependabot_uses_uv_ecosystem() -> None:
    text = (WORKFLOWS.parent / "dependabot.yml").read_text()
    assert 'package-ecosystem: "uv"' in text
    assert 'package-ecosystem: "pip"' not in text
