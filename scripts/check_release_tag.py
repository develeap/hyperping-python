#!/usr/bin/env python3
"""Release guard for the publish workflow.

Refuses to publish unless the pushed tag is exactly ``v<project.version>``
(static ``project.version``, or ``__version__`` in the file named by
``[tool.hatch.version].path`` when the version is dynamic, both read at the
tagged commit; prereleases match literally, e.g. ``v1.3.0-rc1`` needs version
``1.3.0-rc1``) and the tagged commit is reachable from the main branch.
Standard library only, so it runs before any dependency is installed.

    python scripts/check_release_tag.py --tag v1.9.0 --main-ref origin/main
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
import tomllib


def _git(repo: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)


def _dynamic_version(repo: str, sha: str, data: dict) -> str:
    """Read ``__version__`` from the file named by ``[tool.hatch.version].path``."""
    path = data.get("tool", {}).get("hatch", {}).get("version", {}).get("path")
    if not path:
        raise ValueError("version is dynamic but [tool.hatch.version].path is not set")
    shown = _git(repo, "show", f"{sha}:{path}")
    if shown.returncode != 0:
        raise ValueError(f"cannot read version file {path} at {sha}")
    for node in ast.parse(shown.stdout).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets
        ):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value
    raise ValueError(f"no string __version__ assignment found in {path}")


def _project_version(repo: str, sha: str, text: str) -> str:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"pyproject.toml is not valid TOML: {exc}") from exc
    project = data.get("project")
    if not isinstance(project, dict):
        raise ValueError("pyproject.toml has no [project] table")
    version = project.get("version")
    if isinstance(version, str) and version:
        return version
    if "version" in project.get("dynamic", []):
        try:
            return _dynamic_version(repo, sha, data)
        except SyntaxError as exc:
            raise ValueError(f"version file is not valid Python: {exc}") from exc
    raise ValueError("pyproject.toml defines no project version")


def check(tag: str, main_ref: str, repo: str) -> list[str]:
    """Return a list of problems; empty means the tag may be published."""
    commit = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    if commit.returncode != 0:
        return [f"tag {tag!r} does not exist in this repository"]
    sha = commit.stdout.strip()

    problems: list[str] = []

    pyproject = _git(repo, "show", f"{sha}:pyproject.toml")
    if pyproject.returncode != 0:
        problems.append(f"cannot read pyproject.toml at {sha}")
    else:
        try:
            version = _project_version(repo, sha, pyproject.stdout)
        except ValueError as exc:
            problems.append(str(exc))
        else:
            if tag != f"v{version}":
                problems.append(
                    f"tag {tag!r} does not match project version {version!r} "
                    f"(expected tag 'v{version}')"
                )

    ancestor = _git(repo, "merge-base", "--is-ancestor", sha, main_ref)
    if ancestor.returncode == 1:
        problems.append(f"tagged commit {sha} is not an ancestor of {main_ref}")
    elif ancestor.returncode != 0:
        problems.append(f"cannot compare against {main_ref}: {ancestor.stderr.strip()}")

    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tag", required=True, help="tag name, e.g. v1.9.0")
    parser.add_argument("--main-ref", default="origin/main", help="ref the tag must be on")
    parser.add_argument("--repo", default=".", help="repository path")
    args = parser.parse_args(argv)

    problems = check(args.tag, args.main_ref, args.repo)
    for problem in problems:
        print(f"release guard: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
